from django.shortcuts import render, redirect
import logging
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from botocore.exceptions import ClientError

from .models import Transcript
from .utils.audio import get_audio_duration
from .utils.storage import check_s3_connection, generate_s3_key, upload_file_to_s3

# Настройка логирования
logger = logging.getLogger(__name__)

# Create your views here.

def home(request):
    """
    Домашняя страница сервиса
    """
    return render(request, 'index.html')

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
        user_email = request.user.email
        file_id, s3_key = generate_s3_key(user_email, file.name)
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
                name=file.name,
                s3_key=s3_key,
                file_size_bytes=file.size,
                audio_duration_seconds=audio_duration_seconds
            )
            logger.info(f"Создана запись в БД с ID: {transcript.id}")
            
            # Загружаем файл в S3
            upload_file_to_s3(file, s3_key)
            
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
