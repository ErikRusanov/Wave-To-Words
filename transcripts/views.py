from django.shortcuts import render, redirect
import os
import uuid
import json
import subprocess
import tempfile
import boto3
import re
import logging
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.conf import settings
from botocore.exceptions import ClientError, NoCredentialsError, EndpointConnectionError
from django.core.files.storage import default_storage

from .models import Transcript

# Настройка логирования
logger = logging.getLogger(__name__)

# Create your views here.

def home(request):
    """
    Домашняя страница сервиса
    """
    return render(request, 'index.html')

def get_audio_duration(file):
    """
    Определение длительности аудио/видео файла с использованием FFmpeg
    
    Args:
        file: Файл из request.FILES
        
    Returns:
        int: Длительность в секундах
    """
    # Создаем временный файл для FFmpeg
    with tempfile.NamedTemporaryFile(delete=False) as temp_file:
        for chunk in file.chunks():
            temp_file.write(chunk)
        temp_filepath = temp_file.name
    
    try:
        # Запуск FFmpeg для определения длительности
        cmd = [
            'ffmpeg', '-i', temp_filepath, 
            '-hide_banner', '-loglevel', 'error', 
            '-stats', '-show_format', '-show_streams', '-print_format', 'json'
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        output = json.loads(result.stdout)
        
        # Ищем длительность в выводе FFmpeg
        duration = float(output.get('format', {}).get('duration', 0))
        
        return int(duration)
    except subprocess.CalledProcessError:
        # Если FFmpeg не установлен или произошла ошибка, возвращаем значение по умолчанию
        return 0
    except (KeyError, ValueError, json.JSONDecodeError):
        # Если не удалось парсить данные, возвращаем значение по умолчанию
        return 0
    finally:
        # Удаляем временный файл
        try:
            os.unlink(temp_filepath)
        except Exception:
            pass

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

@login_required
def upload_file(request):
    """
    Страница для загрузки аудио/видео файлов.
    """
    if request.method == 'POST':
        file = request.FILES.get('file')
        if not file:
            return JsonResponse({'error': 'Файл не найден'}, status=400)
        
        # Логируем информацию о файле для отладки
        logger.info(f"Получен файл: {file.name}, размер: {file.size} байт")
        
        # Проверяем соединение с S3 перед загрузкой
        s3_connected, s3_message = check_s3_connection()
        if not s3_connected:
            logger.error(f"Ошибка S3: {s3_message}")
            return JsonResponse({'error': f"Ошибка подключения к хранилищу: {s3_message}"}, status=500)
        
        # Генерируем уникальный S3 ключ
        file_id = uuid.uuid4()
        original_filename = file.name
        file_extension = os.path.splitext(original_filename)[1]
        
        # Используем email пользователя в ключе S3, убираем начальный слеш
        user_email = request.user.email
        s3_key = f"uploads/user_{user_email}/{file_id}{file_extension}"
        
        # Логируем S3 ключ для отладки
        logger.info(f"Сгенерированный S3 ключ: {s3_key}")
        
        transcript = None
        try:
            # Определяем длительность файла
            audio_duration_seconds = get_audio_duration(file)
            logger.info(f"Определена длительность файла: {audio_duration_seconds} сек")
            
            # Сбрасываем указатель на начало файла после определения длительности
            file.seek(0)
            
            # Создаем запись в базе данных
            transcript = Transcript.objects.create(
                id=file_id,
                user=request.user,
                name=original_filename,
                s3_key=s3_key,
                file_size_bytes=file.size,
                audio_duration_seconds=audio_duration_seconds
            )
            logger.info(f"Создана запись в БД с ID: {transcript.id}")
            
            # Логируем настройки S3 для отладки (без секретного ключа)
            logger.info(f"S3 настройки: endpoint={settings.AWS_S3_ENDPOINT_URL}, region={settings.AWS_S3_REGION_NAME}, bucket={settings.AWS_STORAGE_BUCKET_NAME}")
            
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
            logger.info(f"Начинаем загрузку файла в S3...")
            s3_client.upload_fileobj(
                file,
                settings.AWS_STORAGE_BUCKET_NAME,
                s3_key,
                ExtraArgs={
                    'ContentType': file.content_type
                }
            )
            logger.info(f"Файл успешно загружен в S3")
            
            # Возвращаем успешный ответ
            return JsonResponse({
                'id': str(transcript.id),
                'name': transcript.name,
                'file_size_bytes': transcript.file_size_bytes,
                'audio_duration_seconds': transcript.audio_duration_seconds,
                'status': transcript.status,
                's3_key': transcript.s3_key
            })
            
        except ClientError as e:
            # В случае ошибки при загрузке в S3
            error_message = f'Ошибка загрузки файла в S3: {str(e)}'
            logger.error(error_message)
            if transcript:
                transcript.status = 'error'
                transcript.save()
                logger.info(f"Статус записи в БД обновлен на 'error'")
            return JsonResponse({'error': error_message}, status=500)
        
        except Exception as e:
            # В случае других ошибок
            error_message = f'Непредвиденная ошибка при обработке запроса: {str(e)}'
            logger.error(error_message, exc_info=True)
            return JsonResponse({'error': error_message}, status=500)
    
    return render(request, 'upload.html')
