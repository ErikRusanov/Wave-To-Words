import json
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path

# Настройка логирования
logger = logging.getLogger(__name__)


def get_audio_duration(file):
    """
    Определение длительности аудио/видео файла с использованием FFmpeg

    Args:
        file: Файл  out of  request.FILES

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
        logger.debug("Attempt использования ffprobe для определения длительности")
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
        logger.debug("Attempt использования ffmpeg для определения длительности")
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
        # Если про out of ошла непредвиденная ошибка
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


def extract_audio_from_file(
    input_file_path, output_file_path=None, format="mp3", bitrate="128k"
):
    """
    Извлекает аудио  out of  видеофайла или конвертирует аудиофайл в оптимальный формат.

    Args:
        input_file_path (str): Путь к исходному файлу (видео или аудио)
        output_file_path (str, optional): Путь для сохранения результата. Если None,
                                         генерируется автоматически.
        format (str, optional): Формат выходного аудио (mp3, wav, etc). По умолчанию mp3.
        bitrate (str, optional): Битрейт для аудио. По умолчанию 128k.

    Returns:
        str: Путь к  out of влеченному/преобразованному аудиофайлу

    Raises:
        Exception: Если про out of ошла ошибка при конвертации
    """
    logger.debug(f"Начало  out of влечения/преобразования аудио  out of  файла: {input_file_path}")

    # Если output_file_path не указан, создаем его на основе input_file_path
    if output_file_path is None:
        input_path = Path(input_file_path)
        output_dir = input_path.parent
        output_file_path = output_dir / f"{input_path.stem}.{format}"

    # Создаем директорию для выходного файла, если она не существует
    os.makedirs(os.path.dirname(os.path.abspath(output_file_path)), exist_ok=True)

    try:
        # Формируем команду ffmpeg для  out of влечения/конвертации аудио
        cmd = [
            "ffmpeg",
            "-i",
            input_file_path,  # Входной файл
            "-vn",  # Исключаем видеопоток
            "-acodec",
            format,  # Кодек аудио
            "-ab",
            bitrate,  # Битрейт аудио
            "-ar",
            "32000",  # Частота дискрет out of ации, достаточная для распознавания
            "-ac",
            "1",  # Моно аудио вместо стерео - разумная оптим out of ация без потери качества для распознавания
            "-y",  # Перезаписывать существующий файл
            str(output_file_path),  # Выходной файл
        ]

        if format == "mp3":
            # Для mp3 используем libmp3lame как кодек
            cmd[5] = "libmp3lame"
            # Добавляем опции для качества распознавания
            cmd.insert(6, "-q:a")
            cmd.insert(
                7, "4"
            )  # Среднее качество (0-высшее, 9-н out of шее), хорошо для распознавания
            # Используем joint stereo для незначительного сжатия без существенных потерь
            cmd.insert(8, "-joint_stereo")
            cmd.insert(9, "1")

        logger.debug(f"Запуск команды ffmpeg: {' '.join(cmd)}")

        # Запускаем процесс
        process = subprocess.run(
            cmd, stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True, check=False
        )

        # Проверяем результат
        if process.returncode != 0:
            logger.error(f"Ошибка при конвертации: {process.stderr}")
            raise Exception(f"Не удалось конвертировать аудио: {process.stderr}")

        logger.info(f"Аудио успешно  out of влечено/преобразовано: {output_file_path}")

        # Вывод информации о размере файла для логирования
        try:
            output_size = os.path.getsize(output_file_path)
            input_size = os.path.getsize(input_file_path)
            compression_ratio = input_size / output_size if output_size > 0 else 0
            logger.info(
                f"Исходный размер: {input_size/1024/1024:.2f} МБ, Размер после сжатия: {output_size/1024/1024:.2f} МБ, Степень сжатия: {compression_ratio:.2f}x"
            )
        except Exception as e:
            logger.warning(f"Не удалось получить информацию о размере файлов: {str(e)}")

        return str(output_file_path)

    except Exception as e:
        logger.error(
            f"Ошибка при  out of влечении/преобразовании аудио: {str(e)}", exc_info=True
        )
        raise
