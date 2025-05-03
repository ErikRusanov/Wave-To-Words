import os
import json
import tempfile
import subprocess
import logging

# Настройка логирования
logger = logging.getLogger(__name__)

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