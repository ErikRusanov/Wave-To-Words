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
    try:
        # Проверка наличия необходимых настроек
        if not settings.AWS_ACCESS_KEY_ID:
            return False, "Отсутствует S3_ACCESS_KEY в настройках"
        if not settings.AWS_SECRET_ACCESS_KEY:
            return False, "Отсутствует S3_SECRET_KEY в настройках"
        if not settings.AWS_STORAGE_BUCKET_NAME:
            return False, "Отсутствует S3_BUCKET_NAME в настройках"
        if not settings.AWS_S3_ENDPOINT_URL:
            return False, "Отсутствует S3_ENDPOINT_URL в настройках"
            
        # Настраиваем клиента S3
        s3_client = boto3.client(
            's3',
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL
        )
        
        # Проверяем существует ли бакет
        s3_client.head_bucket(Bucket=settings.AWS_STORAGE_BUCKET_NAME)
        
        return True, "Соединение установлено"
    
    except NoCredentialsError:
        return False, "Неверные или отсутствующие учетные данные S3"
    except EndpointConnectionError:
        return False, f"Не удалось подключиться к S3 эндпоинту: {settings.AWS_S3_ENDPOINT_URL}"
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', '')
        if error_code == '404':
            return False, f"Бакет {settings.AWS_STORAGE_BUCKET_NAME} не существует"
        elif error_code == '403':
            return False, f"Доступ запрещен к бакету {settings.AWS_STORAGE_BUCKET_NAME}"
        else:
            return False, f"Ошибка S3: {str(e)}"
    except Exception as e:
        return False, f"Непредвиденная ошибка при проверке S3: {str(e)}"

def generate_s3_key(user_email, original_filename):
    """
    Генерирует уникальный S3 ключ для файла
    
    Args:
        user_email: Email пользователя
        original_filename: Исходное имя файла
    
    Returns:
        tuple: (file_id, s3_key) - ID файла и S3 ключ
    """
    file_id = uuid.uuid4()
    file_extension = os.path.splitext(original_filename)[1]
    s3_key = f"uploads/user_{user_email}/{file_id}{file_extension}"
    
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
    # Настраиваем соединение с S3
    s3_client = boto3.client(
        's3',
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        endpoint_url=settings.AWS_S3_ENDPOINT_URL,
        region_name=settings.AWS_S3_REGION_NAME,
        use_ssl=settings.AWS_S3_USE_SSL
    )
    
    # Загружаем файл в S3
    logger.info(f"Начинаем загрузку файла в S3 с ключом: {s3_key}")
    s3_client.upload_fileobj(
        file,
        settings.AWS_STORAGE_BUCKET_NAME,
        s3_key,
        ExtraArgs={
            'ContentType': file.content_type
        }
    )
    logger.info(f"Файл успешно загружен в S3")
    
    return True 