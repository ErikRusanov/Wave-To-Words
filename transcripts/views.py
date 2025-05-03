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
    logger.debug("Запрос домашней страницы")
    return render(request, 'index.html')

@login_required
def upload_file(request):
    """
    Страница для загрузки аудио/видео файлов.
    """
    logger.debug(f"Запрос страницы загрузки файлов от пользователя {request.user.email}")
    
    if request.method == 'POST':
        logger.info(f"Начало обработки POST-запроса от пользователя {request.user.email}")
        
        file = request.FILES.get('file')
        if not file:
            logger.warning("Запрос без файла")
            return JsonResponse({'error': 'Файл не найден'}, status=400)
        
        # Логируем информацию о файле для отладки
        logger.info(f"Получен файл: '{file.name}', размер: {file.size} байт, тип: {file.content_type}")
        
        # Проверка на допустимый тип файла
        accepted_types = ['audio/', 'video/']
        if not any(file.content_type.startswith(t) for t in accepted_types):
            error_msg = f"Недопустимый тип файла: {file.content_type}. Поддерживаются только аудио и видео файлы."
            logger.warning(error_msg)
            return JsonResponse({'error': error_msg}, status=400)
        
        # Проверяем соединение с S3 перед загрузкой
        logger.debug("Проверка соединения с S3")
        s3_connected, s3_message = check_s3_connection()
        if not s3_connected:
            logger.error(f"Ошибка S3: {s3_message}")
            return JsonResponse({'error': f"Ошибка подключения к хранилищу: {s3_message}"}, status=500)
        logger.debug(f"Соединение с S3 установлено: {s3_message}")
        
        # Генерируем уникальный S3 ключ
        user_email = request.user.email
        file_id, s3_key = generate_s3_key(user_email, file.name)
        logger.info(f"Сгенерированный S3 ключ: {s3_key}")
        
        transcript = None
        try:
            # Определяем длительность файла
            logger.debug("Определение длительности файла")
            try:
                audio_duration_seconds = get_audio_duration(file)
                logger.info(f"Определена длительность файла: {audio_duration_seconds} сек")
            except Exception as e:
                logger.warning(f"Не удалось точно определить длительность файла. Ошибка: {str(e)}")
                # Используем приблизительную оценку на основе размера файла
                audio_duration_seconds = max(60, min(file.size / (1024 * 1024) * 60, 10800))
                logger.info(f"Используем приблизительную длительность: {audio_duration_seconds} сек")
            
            # Сбрасываем указатель на начало файла после определения длительности
            file.seek(0)
            logger.debug("Указатель файла сброшен на начало")
            
            # Создаем запись в базе данных
            logger.debug("Создание записи в базе данных")
            transcript = Transcript.objects.create(
                id=file_id,
                user=request.user,
                name=file.name,
                s3_key=s3_key,
                file_size_bytes=file.size,
                audio_duration_seconds=int(audio_duration_seconds)
            )
            logger.info(f"Создана запись в БД с ID: {transcript.id}")
            
            # Загружаем файл в S3
            logger.debug(f"Начало загрузки файла в S3")
            upload_file_to_s3(file, s3_key)
            logger.info(f"Файл {file.name} успешно загружен в S3")
            
            # Возвращаем успешный ответ
            logger.debug("Формирование успешного ответа")
            response_data = {
                'id': str(transcript.id),
                'name': transcript.name,
                'file_size_bytes': transcript.file_size_bytes,
                'audio_duration_seconds': transcript.audio_duration_seconds,
                'status': transcript.status,
                's3_key': transcript.s3_key
            }
            logger.info(f"Отправка успешного ответа пользователю {request.user.email}")
            logger.debug(f"Данные ответа: {response_data}")
            return JsonResponse(response_data)
            
        except ClientError as e:
            # В случае ошибки при загрузке в S3
            error_message = f'Ошибка загрузки файла в S3: {str(e)}'
            logger.error(error_message, exc_info=True)
            
            if transcript:
                logger.debug(f"Обновление статуса записи {transcript.id} на 'error'")
                transcript.status = 'error'
                transcript.save()
                logger.info(f"Статус записи в БД обновлен на 'error'")
            
            logger.warning(f"Отправка ответа об ошибке пользователю {request.user.email}")
            return JsonResponse({'error': error_message}, status=500)
        
        except Exception as e:
            # В случае других ошибок
            error_message = f'Непредвиденная ошибка при обработке запроса: {str(e)}'
            logger.error(error_message, exc_info=True)
            
            if transcript:
                logger.debug(f"Обновление статуса записи {transcript.id} на 'error'")
                transcript.status = 'error'
                transcript.save()
            
            logger.warning(f"Отправка ответа о непредвиденной ошибке пользователю {request.user.email}")
            return JsonResponse({'error': error_message}, status=500)
    
    # GET-запрос
    logger.debug(f"Отображение страницы загрузки файла для пользователя {request.user.email}")
    return render(request, 'upload.html')
