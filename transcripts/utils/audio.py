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
    logger.debug(f"Начало определения длительности файла: {file.name}")
    
    # Создаем временный файл для FFmpeg
    with tempfile.NamedTemporaryFile(delete=False) as temp_file:
        logger.debug(f"Создан временный файл: {temp_file.name}")
        for chunk in file.chunks():
            temp_file.write(chunk)
        temp_filepath = temp_file.name
    logger.debug(f"Файл записан во временный файл")
    
    try:
        # Запуск FFmpeg для определения длительности
        cmd = [
            'ffmpeg', '-i', temp_filepath, 
            '-hide_banner', '-loglevel', 'error', 
            '-stats', '-show_format', '-show_streams', '-print_format', 'json'
        ]
        logger.debug(f"Запуск команды FFmpeg: {' '.join(cmd)}")
        
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        logger.debug(f"Команда FFmpeg выполнена успешно")
        
        output = json.loads(result.stdout)
        logger.debug(f"Результат FFmpeg получен и распарсен")
        
        # Ищем длительность в выводе FFmpeg
        duration = float(output.get('format', {}).get('duration', 0))
        logger.info(f"Определена длительность файла: {duration} секунд")
        
        return int(duration)
    except subprocess.CalledProcessError as e:
        # Если FFmpeg не установлен или произошла ошибка
        logger.error(f"Ошибка выполнения FFmpeg: {str(e)}", exc_info=True)
        logger.warning(f"Stderr FFmpeg: {e.stderr}")
        logger.warning("Возвращаем длительность по умолчанию (0)")
        return 0
    except (KeyError, ValueError, json.JSONDecodeError) as e:
        # Если не удалось парсить данные
        logger.error(f"Ошибка при парсинге вывода FFmpeg: {str(e)}", exc_info=True)
        logger.warning("Возвращаем длительность по умолчанию (0)")
        return 0
    finally:
        # Удаляем временный файл
        try:
            logger.debug(f"Удаление временного файла: {temp_filepath}")
            os.unlink(temp_filepath)
            logger.debug(f"Временный файл удален")
        except Exception as e:
            logger.warning(f"Не удалось удалить временный файл: {str(e)}")
            pass 