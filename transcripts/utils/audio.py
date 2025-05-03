import json
import logging
import os
import re
import subprocess
import tempfile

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
    with tempfile.NamedTemporaryFile(
        delete=False, suffix=os.path.splitext(file.name)[1]
    ) as temp_file:
        logger.debug(
            f"Создан временный файл: {temp_file.name} с расширением {os.path.splitext(file.name)[1]}"
        )
        for chunk in file.chunks():
            temp_file.write(chunk)
        temp_filepath = temp_file.name
    logger.debug(f"Файл записан во временный файл")

    try:
        # Первый метод: использование ffprobe для получения длительности
        logger.debug("Попытка использования ffprobe для определения длительности")
        ffprobe_cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            temp_filepath,
        ]
        logger.debug(f"Запуск команды ffprobe: {' '.join(ffprobe_cmd)}")

        try:
            result = subprocess.run(
                ffprobe_cmd, capture_output=True, text=True, check=False
            )
            logger.debug(f"Команда ffprobe завершилась с кодом: {result.returncode}")

            if result.returncode == 0:
                output = json.loads(result.stdout)
                duration = float(output.get("format", {}).get("duration", 0))
                logger.info(
                    f"Определена длительность файла через ffprobe: {duration} секунд"
                )
                return int(duration)
            else:
                logger.warning(
                    f"ffprobe не смог определить длительность. Stderr: {result.stderr}"
                )
        except Exception as e:
            logger.warning(f"Ошибка при использовании ffprobe: {str(e)}")

        # Второй метод: использование ffmpeg для получения информации
        logger.debug("Попытка использования ffmpeg для определения длительности")
        ffmpeg_cmd = ["ffmpeg", "-i", temp_filepath, "-f", "null", "-"]
        logger.debug(f"Запуск команды ffmpeg: {' '.join(ffmpeg_cmd)}")

        result = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, check=False)

        if (
            result.returncode == 0 or result.returncode == 1
        ):  # ffmpeg часто возвращает 1, но всё равно выводит информацию
            # Ищем длительность в выводе stderr
            duration_match = re.search(
                r"Duration: (\d{2}):(\d{2}):(\d{2})\.(\d{2})", result.stderr
            )
            if duration_match:
                hours, minutes, seconds, centiseconds = map(
                    int, duration_match.groups()
                )
                total_seconds = (
                    hours * 3600 + minutes * 60 + seconds + centiseconds / 100
                )
                logger.info(
                    f"Определена длительность файла через ffmpeg: {total_seconds} секунд"
                )
                return int(total_seconds)
            else:
                logger.warning(
                    "Не удалось найти информацию о длительности в выводе ffmpeg"
                )

        # Если все методы не сработали, используем значение по умолчанию или оценку на основе размера файла
        # Примерная оценка: считаем 1MB ~ 1 минута для аудио файлов среднего качества
        estimated_duration = file.size / (1024 * 1024) * 60
        logger.warning(
            f"Не удалось определить длительность. Оценка на основе размера: {estimated_duration} секунд"
        )

        # Ограничиваем оценку разумными пределами
        if estimated_duration > 10800:  # Не более 3 часов
            estimated_duration = 10800

        return int(estimated_duration)

    except Exception as e:
        # Если произошла непредвиденная ошибка
        logger.error(
            f"Непредвиденная ошибка при определении длительности: {str(e)}",
            exc_info=True,
        )
        # Примерная оценка на основе размера файла как запасной вариант
        estimated_duration = max(60, min(file.size / (1024 * 1024) * 60, 10800))
        logger.warning(f"Используем оценку длительности: {estimated_duration} секунд")
        return int(estimated_duration)

    finally:
        # Удаляем временный файл
        try:
            logger.debug(f"Удаление временного файла: {temp_filepath}")
            os.unlink(temp_filepath)
            logger.debug(f"Временный файл удален")
        except Exception as e:
            logger.warning(f"Не удалось удалить временный файл: {str(e)}")
