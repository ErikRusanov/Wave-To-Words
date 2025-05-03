import boto3
import logging
import uuid
import os
from django.conf import settings
from botocore.exceptions import ClientError, NoCredentialsError, EndpointConnectionError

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
        logger.debug(f"Настройка клиента S3: endpoint={settings.AWS_S3_ENDPOINT_URL}, region={settings.AWS_S3_REGION_NAME}")
        s3_client = boto3.client(
            's3',
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL
        )
        logger.debug("Клиент S3 настроен успешно")
        
        # Проверяем существует ли бакет
        logger.debug(f"Проверка существования бакета: {settings.AWS_STORAGE_BUCKET_NAME}")
        s3_client.head_bucket(Bucket=settings.AWS_STORAGE_BUCKET_NAME)
        logger.debug(f"Бакет {settings.AWS_STORAGE_BUCKET_NAME} существует и доступен")
        
        logger.info("Соединение с S3 успешно установлено")
        return True, "Соединение установлено"
    
    except NoCredentialsError:
        error_msg = "Неверные или отсутствующие учетные данные S3"
        logger.error(error_msg)
        return False, error_msg
    except EndpointConnectionError:
        error_msg = f"Не удалось подключиться к S3 эндпоинту: {settings.AWS_S3_ENDPOINT_URL}"
        logger.error(error_msg)
        return False, error_msg
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', '')
        if error_code == '404':
            error_msg = f"Бакет {settings.AWS_STORAGE_BUCKET_NAME} не существует"
            logger.error(error_msg)
            return False, error_msg
        elif error_code == '403':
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
    logger.debug(f"Генерация S3 ключа для файла: {original_filename}, пользователь: {user_email}")
    
    file_id = uuid.uuid4()
    logger.debug(f"Сгенерирован UUID: {file_id}")
    
    file_extension = os.path.splitext(original_filename)[1]
    logger.debug(f"Получено расширение файла: {file_extension}")
    
    s3_key = f"uploads/user_{user_email}/{file_id}{file_extension}"
    logger.debug(f"Сформирован S3 ключ: {s3_key}")
    
    return file_id, s3_key

def upload_file_to_s3(file, s3_key):
    """
    Загружает файл в S3 хранилище
    
    Args:
        file: Файл для загрузки
        s3_key: Ключ для сохранения в S3
    
    Returns:
        bool: Успешность загрузки
    
    Raises:
        ClientError: Ошибка при загрузке в S3
    """
    logger.debug(f"Начало загрузки файла '{file.name}' в S3")
    logger.debug(f"Размер файла: {file.size} байт, тип: {file.content_type}")
    
    # Настраиваем соединение с S3
    logger.debug(f"Настройка клиента S3: endpoint={settings.AWS_S3_ENDPOINT_URL}, region={settings.AWS_S3_REGION_NAME}")
    s3_client = boto3.client(
        's3',
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        endpoint_url=settings.AWS_S3_ENDPOINT_URL,
        region_name=settings.AWS_S3_REGION_NAME,
        use_ssl=settings.AWS_S3_USE_SSL
    )
    logger.debug("Клиент S3 настроен успешно")
    
    # Загружаем файл в S3
    logger.debug(f"Загрузка файла в S3 с ключом: {s3_key}, в бакет: {settings.AWS_STORAGE_BUCKET_NAME}")
    s3_client.upload_fileobj(
        file,
        settings.AWS_STORAGE_BUCKET_NAME,
        s3_key,
        ExtraArgs={
            'ContentType': file.content_type
        }
    )
    logger.info(f"Файл '{file.name}' успешно загружен в S3 с ключом: {s3_key}")
    
    return True 