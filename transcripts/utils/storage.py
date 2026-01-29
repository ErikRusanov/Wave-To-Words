import logging
import os
import threading
import time
import uuid

import boto3
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

# Настройка логирования
logger = logging.getLogger(__name__)


def check_s3_connection():
    """
    Проверяет соединение с S3 хранилищем и существование бакета

    Returns:
        tuple: (success, message)
    """
    logger.debug("Начало проверки соединения с S3")

    try:
        # Проверка наличия необходимых настроек
        if not settings.AWS_ACCESS_KEY_ID:
            logger.error("Отсутствует S3_ACCESS_KEY в настройках")
            return False, "Отсутствует S3_ACCESS_KEY в настройках"
        if not settings.AWS_SECRET_ACCESS_KEY:
            logger.error("Отсутствует S3_SECRET_KEY в настройках")
            return False, "Отсутствует S3_SECRET_KEY в настройках"
        if not settings.AWS_STORAGE_BUCKET_NAME:
            logger.error("Отсутствует S3_BUCKET_NAME в настройках")
            return False, "Отсутствует S3_BUCKET_NAME в настройках"
        if not settings.AWS_S3_ENDPOINT_URL:
            logger.error("Отсутствует S3_ENDPOINT_URL в настройках")
            return False, "Отсутствует S3_ENDPOINT_URL в настройках"

        logger.debug("Все необходимые настройки S3 найдены")

        # Настраиваем клиента S3
        logger.debug(
            f"Настройка клиента S3: endpoint={settings.AWS_S3_ENDPOINT_URL}, region={settings.AWS_S3_REGION_NAME}"
        )
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )
        logger.debug("Клиент S3 настроен успешно")

        # Проверяем существует ли бакет
        logger.debug(
            f"Проверка существования бакета: {settings.AWS_STORAGE_BUCKET_NAME}"
        )
        s3_client.head_bucket(Bucket=settings.AWS_STORAGE_BUCKET_NAME)
        logger.debug(f"Бакет {settings.AWS_STORAGE_BUCKET_NAME} существует и доступен")

        logger.info("Соединение с S3 успешно установлено")
        return True, "Соединение установлено"

    except NoCredentialsError:
        error_msg = "Неверные или отсутствующие учетные данные S3"
        logger.error(error_msg)
        return False, error_msg
    except EndpointConnectionError:
        error_msg = (
            f"Не удалось подключиться к S3 эндпоинту: {settings.AWS_S3_ENDPOINT_URL}"
        )
        logger.error(error_msg)
        return False, error_msg
    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        if error_code == "404":
            error_msg = f"Бакет {settings.AWS_STORAGE_BUCKET_NAME} не существует"
            logger.error(error_msg)
            return False, error_msg
        elif error_code == "403":
            error_msg = f"Доступ запрещен к бакету {settings.AWS_STORAGE_BUCKET_NAME}"
            logger.error(error_msg)
            return False, error_msg
        else:
            error_msg = f"Ошибка S3: {str(e)}"
            logger.error(error_msg, exc_info=True)
            return False, error_msg
    except Exception as e:
        error_msg = f"Непредвиденная ошибка при проверке S3: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return False, error_msg


def generate_s3_key(user_email, original_filename):
    """
    Генерирует уникальный S3 ключ для файла

    Args:
        user_email: Email пользователя
        original_filename: Исходное имя файла

    Returns:
        tuple: (file_id, s3_key) - ID файла и S3 ключ
    """
    logger.debug(
        f"Генерация S3 ключа для файла: {original_filename}, пользователь: {user_email}"
    )

    file_id = uuid.uuid4()
    logger.debug(f"Сгенерирован UUID: {file_id}")

    file_extension = os.path.splitext(original_filename)[1]
    logger.debug(f"Получено расширение файла: {file_extension}")

    s3_key = f"uploads/user_{user_email}/{file_id}{file_extension}"
    logger.debug(f"Сформирован S3 ключ: {s3_key}")

    return file_id, s3_key


# Класс для отслеживания прогресса загрузки
class ProgressPercentage:
    def __init__(self, file_obj, on_progress=None, upload_id=None):
        self._file_obj = file_obj
        self._size = file_obj.size
        self._seen_so_far = 0
        self._lock = threading.Lock()
        self._on_progress = (
            on_progress  # Функция обратного вызова для обновления прогресса
        )
        self._upload_id = upload_id  # ID загрузки для идентификации в клиенте
        self._last_report_time = 0  # Время последнего отправленного обновления
        self._report_interval = 0.5  # Интервал между обновлениями в секундах

    def __call__(self, bytes_amount):
        with self._lock:
            self._seen_so_far += bytes_amount
            percentage = (self._seen_so_far / self._size) * 100
            logger.debug(f"Прогресс загрузки в S3: {percentage:.2f}%")

            # Если есть функция обратного вызова и прошло достаточно времени с последнего отчета
            current_time = time.time()
            if self._on_progress and (
                current_time - self._last_report_time >= self._report_interval
            ):
                self._last_report_time = current_time
                # Рассчитываем общий процент с учетом ранее достигнутых 80%
                total_percentage = 80 + (
                    percentage * 0.2
                )  # 20% прогрессбара для S3 загрузки
                self._on_progress(
                    self._upload_id, round(percentage, 2), round(total_percentage, 2)
                )


def upload_file_to_s3(file, s3_key, on_progress=None, upload_id=None):
    """
    Загружает файл в S3 хранилище

    Args:
        file: Файл для загрузки
        s3_key: Ключ для сохранения в S3
        on_progress: Функция обратного вызова для обновления прогресса (опционально)
        upload_id: ID загрузки для идентификации в клиенте (опционально)

    Returns:
        bool: Успешность загрузки

    Raises:
        ClientError: Ошибка при загрузке в S3
    """
    logger.debug(f"Начало загрузки файла '{file.name}' в S3")
    logger.debug(f"Размер файла: {file.size} байт, тип: {file.content_type}")

    # Настраиваем соединение с S3
    logger.debug(
        f"Настройка клиента S3: endpoint={settings.AWS_S3_ENDPOINT_URL}, region={settings.AWS_S3_REGION_NAME}"
    )
    s3_client = boto3.client(
        "s3",
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        endpoint_url=settings.AWS_S3_ENDPOINT_URL,
        region_name=settings.AWS_S3_REGION_NAME,
        use_ssl=settings.AWS_S3_USE_SSL,
    )
    logger.debug("Клиент S3 настроен успешно")

    # Колбэк для отслеживания прогресса загрузки
    progress_callback = ProgressPercentage(file, on_progress, upload_id)

    # Загружаем файл в S3
    logger.debug(
        f"Uploading file to S3 с ключом: {s3_key}, в бакет: {settings.AWS_STORAGE_BUCKET_NAME}"
    )
    s3_client.upload_fileobj(
        file,
        settings.AWS_STORAGE_BUCKET_NAME,
        s3_key,
        ExtraArgs={"ContentType": file.content_type},
        Callback=progress_callback,
    )
    logger.info(f"Файл '{file.name}' успешно загружен в S3 с ключом: {s3_key}")

    # Сообщаем о 100% загрузке в S3 (на случай, если последнее обновление не прошло через колбэк)
    if on_progress and upload_id:
        on_progress(upload_id, 100.0, 100.0)

    return True


def delete_file_from_s3(s3_key):
    """
    Удаляет файл  out of  S3 хранилища по ключу

    Args:
        s3_key: Ключ файла в S3

    Returns:
        bool: Успешность удаления

    Raises:
        ClientError: Ошибка при удалении  out of  S3
    """
    logger.debug(f"Начало удаления файла  out of  S3 с ключом: {s3_key}")

    try:
        # Настраиваем соединение с S3
        logger.debug(
            f"Настройка клиента S3: endpoint={settings.AWS_S3_ENDPOINT_URL}, region={settings.AWS_S3_REGION_NAME}"
        )
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )
        logger.debug("Клиент S3 настроен успешно")

        # Удаляем файл  out of  S3
        s3_client.delete_object(Bucket=settings.AWS_STORAGE_BUCKET_NAME, Key=s3_key)
        logger.info(f"Файл с ключом '{s3_key}' успешно удален  out of  S3")
        return True

    except NoCredentialsError:
        error_msg = "Неверные или отсутствующие учетные данные S3"
        logger.error(error_msg)
        return False
    except ClientError as e:
        error_msg = f"Ошибка S3 при удалении файла: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return False
    except Exception as e:
        error_msg = f"Непредвиденная ошибка при удалении файла  out of  S3: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return False


def delete_multiple_files_from_s3(s3_keys):
    """
    Удаляет несколько файлов  out of  S3 хранилища по списку ключей

    Args:
        s3_keys: Список ключей файлов в S3

    Returns:
        tuple: (success, errors) - Успешность удаления и список ошибок

    Raises:
        ClientError: Ошибка при удалении  out of  S3
    """
    if not s3_keys:
        logger.warning("Пустой список ключей для удаления  out of  S3")
        return True, []

    logger.debug(f"Начало пакетного удаления {len(s3_keys)} файлов  out of  S3")

    try:
        # Настраиваем соединение с S3
        logger.debug(
            f"Настройка клиента S3: endpoint={settings.AWS_S3_ENDPOINT_URL}, region={settings.AWS_S3_REGION_NAME}"
        )
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )
        logger.debug("Клиент S3 настроен успешно")

        # Формируем список объектов для удаления
        objects = [{"Key": key} for key in s3_keys]

        # Удаляем файлы пакетно  out of  S3
        response = s3_client.delete_objects(
            Bucket=settings.AWS_STORAGE_BUCKET_NAME,
            Delete={"Objects": objects, "Quiet": False},
        )

        # Обрабатываем результат
        deleted = response.get("Deleted", [])
        errors = response.get("Errors", [])

        logger.info(f"Успешно удалено {len(deleted)}  out of  {len(s3_keys)} файлов  out of  S3")
        if errors:
            logger.warning(f"Ошибки при удалении {len(errors)} файлов  out of  S3: {errors}")

        return len(errors) == 0, errors

    except NoCredentialsError:
        error_msg = "Неверные или отсутствующие учетные данные S3"
        logger.error(error_msg)
        return False, [{"Key": key, "Message": error_msg} for key in s3_keys]
    except ClientError as e:
        error_msg = f"Ошибка S3 при пакетном удалении файлов: {str(e)}"
        logger.error(error_msg, exc_info=True)
        return False, [{"Key": key, "Message": error_msg} for key in s3_keys]
    except Exception as e:
        error_msg = (
            f"Непредвиденная ошибка при пакетном удалении файлов  out of  S3: {str(e)}"
        )
        logger.error(error_msg, exc_info=True)
        return False, [{"Key": key, "Message": error_msg} for key in s3_keys]


def get_s3_client():
    """
    Создает клиент для работы с S3-совместимым хранилищем.

    Returns:
        boto3.client: Клиент для работы с S3
    """
    try:
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )
        return s3_client
    except (AttributeError, ImproperlyConfigured) as e:
        logger.error(f"Ошибка при создании S3 клиента: {str(e)}")
        return None


def download_file_from_s3(s3_key, local_file_path):
    """
    Скачивает файл  out of  S3-совместимого хранилища.

    Args:
        s3_key (str): Ключ объекта в S3
        local_file_path (str): Путь для сохранения файла локально

    Returns:
        bool: True если файл успешно скачан, False в случае ошибки
    """
    s3_client = get_s3_client()
    if not s3_client:
        logger.error("Не удалось создать S3 клиент")
        return False

    try:
        # Проверяем, существует ли родительская директория и создаем её при необходимости
        os.makedirs(os.path.dirname(local_file_path), exist_ok=True)

        # Скачиваем файл
        logger.info(
            f"Скачивание файла  out of  бакета {settings.AWS_STORAGE_BUCKET_NAME}, ключ: {s3_key}"
        )
        s3_client.download_file(
            settings.AWS_STORAGE_BUCKET_NAME, s3_key, local_file_path
        )
        logger.info(f"Файл успешно скачан: {local_file_path}")
        return True
    except ClientError as e:
        logger.error(f"Ошибка при скачивании файла  out of  S3: {str(e)}")
        return False
    except Exception as e:
        logger.error(f"Непредвиденная ошибка при скачивании файла  out of  S3: {str(e)}")
        return False


def get_s3_file_url(s3_key, expires_in=3600):
    """
    Генерирует временную URL-ссылку для доступа к файлу в S3.

    Args:
        s3_key (str): Ключ объекта в S3
        expires_in (int): Время ж out of ни ссылки в секундах (по умолчанию 1 час)

    Returns:
        str: URL для доступа к файлу или None в случае ошибки
    """
    s3_client = get_s3_client()
    if not s3_client:
        logger.error("Не удалось создать S3 клиент")
        return None

    try:
        # Генерируем предподписанный URL для доступа к файлу
        url = s3_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.AWS_STORAGE_BUCKET_NAME, "Key": s3_key},
            ExpiresIn=expires_in,
        )
        logger.info(
            f"Создан временный URL для доступа к файлу {s3_key}, срок действия: {expires_in} сек"
        )
        return url
    except ClientError as e:
        logger.error(f"Ошибка при создании URL для файла  out of  S3: {str(e)}")
        return None
    except Exception as e:
        logger.error(
            f"Непредвиденная ошибка при создании URL для файла  out of  S3: {str(e)}"
        )
        return None
