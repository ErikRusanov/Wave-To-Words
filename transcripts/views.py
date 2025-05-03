from django.shortcuts import render, redirect
import os
import uuid
import json
import subprocess
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.contrib import messages

from .models import Transcript

# Create your views here.

def home(request):
    """
    Домашняя страница сервиса
    """
    return render(request, 'transcripts/home.html')

@login_required
def upload_file(request):
    """
    Представление для загрузки аудио/видео файлов.
    Поддерживает HTML-форму с AJAX.
    """
    # Если запрос GET, отображаем форму загрузки
    if request.method == 'GET':
        return render(request, 'transcripts/upload.html')
    
    # Обработка POST-запросов для загрузки файлов через AJAX
    if request.method != 'POST':
        return JsonResponse({'error': 'Поддерживается только метод POST'}, status=405)
    
    if 'file' not in request.FILES:
        return JsonResponse({'error': 'Файл не был загружен'}, status=400)
    
    uploaded_file = request.FILES['file']
    
    # Получаем размер файла в байтах
    file_size_bytes = uploaded_file.size
    
    # Получаем исходное имя файла
    original_filename = uploaded_file.name
    
    # Сохраняем файл временно для анализа длительности
    temp_path = f"/tmp/{original_filename}"
    with open(temp_path, 'wb+') as destination:
        for chunk in uploaded_file.chunks():
            destination.write(chunk)
    
    try:
        # Извлекаем длительность с помощью ffmpeg
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', 
             '-of', 'json', temp_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        
        if result.returncode != 0:
            raise Exception(f"Ошибка ffprobe: {result.stderr}")
        
        duration_info = json.loads(result.stdout)
        audio_duration_seconds = int(float(duration_info['format']['duration']))
        
    except Exception as e:
        # Если мы не можем определить длительность, возвращаем ошибку
        os.remove(temp_path)
        return JsonResponse({'error': f'Не удалось извлечь длительность: {str(e)}'}, status=400)
    finally:
        # Удаляем временный файл
        if os.path.exists(temp_path):
            os.remove(temp_path)
    
    # Генерируем уникальный S3-ключ на основе email пользователя и UUID
    file_extension = os.path.splitext(original_filename)[1]
    unique_uuid = str(uuid.uuid4())
    s3_key = f"transcripts/user_{request.user.email}/{unique_uuid}{file_extension}"
    
    # Создаем новую запись транскрипта
    transcript = Transcript.objects.create(
        user=request.user,
        name=original_filename,
        s3_key=s3_key,
        file_size_bytes=file_size_bytes,
        audio_duration_seconds=audio_duration_seconds
    )
    
    return JsonResponse({
        'id': str(transcript.id),
        'name': transcript.name,
        's3_key': transcript.s3_key,
        'file_size_bytes': transcript.file_size_bytes,
        'audio_duration_seconds': transcript.audio_duration_seconds,
        'status': transcript.status
    })
