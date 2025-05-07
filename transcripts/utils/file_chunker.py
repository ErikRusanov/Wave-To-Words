import concurrent.futures
import json
import logging
import os
import re
import subprocess
import tempfile

from django.conf import settings

logger = logging.getLogger("transcripts")


class FileChunkerError(Exception):
    """Исключение для ошибок при разбиении файла на чанки"""


def _get_audio_duration(file_path):
    """
    Получает длительность аудиофайла в секундах, используя FFmpeg.

    Args:
        file_path (str): Путь к аудиофайлу

    Returns:
        float: Длительность аудиофайла в секундах
    """
    try:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            file_path,
        ]

        result = subprocess.run(
            cmd, stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True, check=False
        )

        if result.returncode != 0:
            logger.error(f"Ошибка при получении длительности файла: {result.stderr}")
            return None

        output = json.loads(result.stdout)
        duration = float(output.get("format", {}).get("duration", 0))
        return duration

    except Exception as e:
        logger.error(f"Ошибка при получении длительности файла: {str(e)}")
        return None


def _process_audio_chunk(chunk_info):
    """
    Создает один чанк аудиофайла, используя FFmpeg для корректного разделения.

    Args:
        chunk_info (dict): Информация о чанке (номер, путь к файлу, начальное время, длительность, выходная директория)

    Returns:
        str: Путь к созданному файлу чанка
    """
    try:
        chunk_index = chunk_info["index"]
        input_file_path = chunk_info["input_file"]
        start_time = chunk_info["start_time"]  # в секундах
        chunk_duration = chunk_info["duration"]  # в секундах
        output_dir = chunk_info["output_dir"]

        # Определяем формат входного файла
        input_ext = os.path.splitext(input_file_path)[1].lower()
        # Если расширение файла не указано или это не аудио формат, используем mp3
        if not input_ext or input_ext not in [".mp3", ".wav", ".ogg", ".aac", ".m4a"]:
            output_format = "mp3"
        else:
            output_format = input_ext[1:]  # Убираем точку в начале

        # Получаем имя входного файла без расширения для формирования имени выходного файла
        input_filename = os.path.basename(os.path.splitext(input_file_path)[0])

        # Формируем имя файла чанка с правильным расширением
        output_file_path = os.path.join(
            output_dir, f"{input_filename}_chunk{chunk_index:03d}.{output_format}"
        )

        # Создаем директорию для выходного файла, если она не существует
        os.makedirs(os.path.dirname(output_file_path), exist_ok=True)

        # Формируем команду FFmpeg для корректного разделения аудио
        cmd = [
            "ffmpeg",
            "-y",  # Перезаписывать файл если существует
            "-ss",
            str(start_time),  # Начальное время
            "-i",
            input_file_path,  # Входной файл
            "-t",
            str(chunk_duration),  # Длительность чанка
            "-acodec",
            "copy",  # Копировать аудио без перекодирования
            output_file_path,  # Выходной файл
        ]

        logger.debug(f"Запуск команды FFmpeg: {' '.join(cmd)}")

        # Запускаем FFmpeg для создания чанка
        process = subprocess.run(
            cmd, stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True, check=False
        )

        if process.returncode != 0:
            logger.error(f"Ошибка при создании чанка {chunk_index}: {process.stderr}")

            # Если произошла ошибка с копированием, попробуем перекодировать
            if (
                "Error initializing" in process.stderr
                or "Invalid argument" in process.stderr
            ):
                logger.info(
                    f"Попытка перекодирования чанка {chunk_index} вместо копирования"
                )
                cmd = [
                    "ffmpeg",
                    "-y",  # Перезаписывать файл если существует
                    "-ss",
                    str(start_time),  # Начальное время
                    "-i",
                    input_file_path,  # Входной файл
                    "-t",
                    str(chunk_duration),  # Длительность чанка
                    "-acodec",
                    (
                        "libmp3lame" if output_format == "mp3" else "pcm_s16le"
                    ),  # Кодек для mp3 или wav
                    "-ar",
                    "44100",  # Частота дискретизации
                    "-ab",
                    "128k",  # Битрейт для аудио
                    output_file_path,  # Выходной файл
                ]

                logger.debug(f"Повторная попытка с перекодированием: {' '.join(cmd)}")

                process = subprocess.run(
                    cmd,
                    stderr=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    check=False,
                )

                if process.returncode != 0:
                    logger.error(
                        f"Ошибка при перекодировании чанка {chunk_index}: {process.stderr}"
                    )
                    return None

        # Проверяем, что файл был создан и не пустой
        if (
            not os.path.exists(output_file_path)
            or os.path.getsize(output_file_path) == 0
        ):
            logger.error(f"Не удалось создать чанк {chunk_index} или файл пустой")
            return None

        logger.debug(
            f"Создан чанк {chunk_index} файла {os.path.basename(input_file_path)}: {output_file_path}"
        )
        return output_file_path

    except Exception as e:
        logger.error(f"Ошибка при обработке чанка {chunk_info['index']}: {str(e)}")
        return None


def chunk_file(input_file, output_dir=None, chunk_size_mb=None, max_threads=None):
    """
    Разбивает аудиофайл на чанки используя FFmpeg и многопоточность.

    Args:
        input_file (str): Путь к входному файлу
        output_dir (str, optional): Директория для сохранения чанков. По умолчанию используется временная директория.
        chunk_size_mb (int, optional): Размер чанка в мегабайтах (приблизительный). По умолчанию используется значение из настроек.
        max_threads (int, optional): Максимальное количество потоков. По умолчанию используется значение из настроек.

    Returns:
        list: Список путей к созданным файлам-чанкам

    Raises:
        FileChunkerError: Если произошла ошибка при разбиении файла
    """
    # Получаем настройки из конфигурации Django
    if chunk_size_mb is None:
        chunk_size_mb = settings.FILE_PROCESSING.get("CHUNK_SIZE_MB", 5)

    if max_threads is None:
        max_threads = settings.FILE_PROCESSING.get("MAX_THREADS", 4)

    if output_dir is None:
        # Если директория не указана, используем временную или настроенную директорию
        output_dir = settings.FILE_PROCESSING.get(
            "TEMP_CHUNKS_DIR", os.path.join(tempfile.gettempdir(), "wave2words_chunks")
        )
        os.makedirs(output_dir, exist_ok=True)

    logger.info(
        f"Разбиение файла {input_file} на чанки размером ~{chunk_size_mb}MB "
        f"с использованием {max_threads} потоков в директорию {output_dir}"
    )

    try:
        # Проверяем, существует ли файл
        if not os.path.exists(input_file):
            raise FileChunkerError(f"Входной файл не существует: {input_file}")

        # Получаем длительность аудиофайла
        duration = _get_audio_duration(input_file)
        if duration is None or duration <= 0:
            raise FileChunkerError(
                f"Не удалось определить длительность файла или файл пустой: {input_file}"
            )

        # Получаем размер файла для информационных целей
        file_size = os.path.getsize(input_file)
        bitrate = file_size * 8 / duration  # биты в секунду

        # Рассчитываем длительность чанка на основе размера в МБ и битрейта
        # битрейт в бит/с * секунды = биты, делим на 8 для получения байтов, делим на 1024^2 для получения MB
        chunk_size_bytes = chunk_size_mb * 1024 * 1024
        chunk_duration = (chunk_size_bytes * 8) / bitrate  # в секундах

        # Если расчетная длительность слишком маленькая, устанавливаем минимум в 5 секунд
        chunk_duration = max(5, chunk_duration)

        # Вычисляем количество чанков
        num_chunks = int(duration / chunk_duration) + (
            1 if duration % chunk_duration > 0 else 0
        )

        logger.debug(
            f"Длительность файла: {duration:.2f} секунд, битрейт: {bitrate/1024:.2f} Kbps, "
            f"длительность чанка: {chunk_duration:.2f} секунд, количество чанков: {num_chunks}"
        )

        # Подготавливаем информацию о чанках для обработки
        chunk_infos = []
        for i in range(num_chunks):
            start_time = i * chunk_duration
            # Для последнего чанка устанавливаем точную длительность, чтобы не выйти за пределы файла
            if i == num_chunks - 1:
                this_chunk_duration = duration - start_time
            else:
                this_chunk_duration = chunk_duration

            chunk_infos.append(
                {
                    "index": i,
                    "input_file": input_file,
                    "start_time": start_time,
                    "duration": this_chunk_duration,
                    "output_dir": output_dir,
                }
            )

        # Используем ThreadPoolExecutor для параллельной обработки чанков
        valid_chunk_files = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_threads) as executor:
            # Запускаем обработку чанков в параллельных потоках
            future_to_chunk = {
                executor.submit(_process_audio_chunk, chunk_info): chunk_info
                for chunk_info in chunk_infos
            }

            # Обрабатываем результаты по мере завершения потоков
            for future in concurrent.futures.as_completed(future_to_chunk):
                chunk_info = future_to_chunk[future]
                try:
                    chunk_file = future.result()
                    if chunk_file:
                        valid_chunk_files.append(chunk_file)
                    else:
                        logger.warning(f"Не удалось создать чанк {chunk_info['index']}")
                except Exception as e:
                    logger.error(
                        f"Ошибка при обработке чанка {chunk_info['index']}: {str(e)}"
                    )

        # Сортируем чанки по номеру
        valid_chunk_files.sort(
            key=lambda x: int(re.search(r"_chunk(\d+)\.", x).group(1))
        )

        if not valid_chunk_files:
            raise FileChunkerError("Не удалось создать ни одного валидного чанка")

        logger.info(f"Файл успешно разбит на {len(valid_chunk_files)} чанков")
        return valid_chunk_files

    except Exception as e:
        logger.error(f"Ошибка при разбиении файла: {str(e)}")
        raise FileChunkerError(f"Не удалось разбить файл: {str(e)}")


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print(
            f"Использование: {sys.argv[0]} <input_file> [output_dir] [chunk_size_mb] [max_threads]"
        )
        sys.exit(1)

    input_file = sys.argv[1]
    output_dir = sys.argv[2] if len(sys.argv) > 2 else None
    chunk_size_mb = int(sys.argv[3]) if len(sys.argv) > 3 else None
    max_threads = int(sys.argv[4]) if len(sys.argv) > 4 else None

    try:
        chunks = chunk_file(input_file, output_dir, chunk_size_mb, max_threads)
        print(f"Файл успешно разбит на {len(chunks)} чанков:")
        for chunk in chunks:
            print(f"  - {chunk}")
    except FileChunkerError as e:
        print(f"Ошибка: {str(e)}")
        sys.exit(1)
