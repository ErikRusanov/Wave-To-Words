import concurrent.futures
import logging
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.utils import timezone

from transcripts.models import Transcript
from transcripts.utils.audio import extract_audio_from_file
from transcripts.utils.file_chunker import FileChunkerError, chunk_file
from transcripts.utils.storage import download_file_from_s3

logger = logging.getLogger("transcripts")


class TranscriptionWorker:
    """
    Воркер для обработки транскриптов.
    Берет из БД записи в статусе "В очереди" (queued) и обрабатывает их параллельно.
    """

    def __init__(self, batch_size=20, max_workers=None):
        """
        Инициализация воркера.

        Args:
            batch_size (int): Максимальное количество транскриптов для одновременной обработки
            max_workers (int, optional): Максимальное количество потоков для параллельной обработки.
                                        Если None, будет использовано значение batch_size
        """
        self.batch_size = batch_size
        self.max_workers = max_workers if max_workers is not None else batch_size

        # Создаем временную директорию для скачивания файлов, если она не существует
        self.download_dir = os.path.join(tempfile.gettempdir(), "wave2words_downloads")
        os.makedirs(self.download_dir, exist_ok=True)

        # Директория для хранения чанков
        self.chunks_dir = settings.FILE_PROCESSING.get(
            "TEMP_CHUNKS_DIR", os.path.join(tempfile.gettempdir(), "wave2words_chunks")
        )
        os.makedirs(self.chunks_dir, exist_ok=True)

        # Директория для хранения преобразованных аудиофайлов
        self.audio_dir = os.path.join(tempfile.gettempdir(), "wave2words_audio")
        os.makedirs(self.audio_dir, exist_ok=True)

    def process_transcripts(self):
        """
        Обработка транскриптов, находящихся в очереди.
        Обрабатывает транскрипты параллельно.

        Returns:
            int: Количество обработанных транскриптов
        """
        # Получаем до batch_size транскриптов со статусом 'queued'
        queued_transcripts = Transcript.objects.filter(status="queued")[
            : self.batch_size
        ]

        count = queued_transcripts.count()
        if count == 0:
            logger.info("Нет транскриптов в очереди")
            return 0

        logger.info(f"Найдено {count} транскрипт(ов) в очереди")

        # Обновляем статус всех транскриптов на "processing"
        transcript_ids = []
        for transcript in queued_transcripts:
            transcript_ids.append(transcript.id)
            # Обновляем статус транскрипта
            transcript.status = "processing"
            transcript.processing_started_at = timezone.now()
            transcript.save()
            logger.info(f"Транскрипт {transcript.id} '{transcript.name}' взят в работу")

        # Параллельная обработка транскриптов
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            # Запускаем обработку транскриптов в параллельных потоках
            future_to_transcript = {
                executor.submit(self._process_single_transcript, transcript): transcript
                for transcript in queued_transcripts
            }

            # Обрабатываем результаты по мере завершения потоков
            for future in concurrent.futures.as_completed(future_to_transcript):
                transcript = future_to_transcript[future]
                try:
                    success = future.result()
                    if success:
                        logger.info(f"Транскрипт {transcript.id} успешно обработан")
                    else:
                        logger.warning(
                            f"Ошибка при обработке транскрипта {transcript.id}"
                        )
                except Exception as e:
                    logger.error(
                        f"Непредвиденная ошибка при обработке транскрипта {transcript.id}: {str(e)}",
                        exc_info=True,
                    )

        logger.info(f"Параллельно обработано {count} транскрипт(ов)")
        return count

    def _process_single_transcript(self, transcript):
        """
        Обрабатывает один транскрипт: скачивает из S3, преобразовывает аудио и разбивает на чанки.

        Args:
            transcript: Объект транскрипта для обработки

        Returns:
            bool: True в случае успеха, False в случае ошибки
        """
        transcript_id = transcript.id
        transcript_name = transcript.name
        s3_key = transcript.s3_key

        try:
            # Создаем уникальное имя для локального файла
            file_extension = os.path.splitext(transcript_name)[1]
            original_file_path = os.path.join(
                self.download_dir, f"{transcript_id}{file_extension}"
            )

            # Скачиваем файл из S3
            logger.info(f"Скачивание файла из S3: {s3_key} -> {original_file_path}")
            download_success = download_file_from_s3(s3_key, original_file_path)

            if not download_success:
                logger.error(f"Не удалось скачать файл из S3: {s3_key}")
                transcript.status = "error"
                transcript.save()
                return False

            # Преобразуем файл в оптимальный аудиоформат
            audio_format = "mp3"  # Можно указать "wav" или другой формат
            audio_file_path = os.path.join(
                self.audio_dir, f"{transcript_id}.{audio_format}"
            )

            logger.info(
                f"Преобразование файла в аудиоформат: {original_file_path} -> {audio_file_path}"
            )
            try:
                # Извлекаем аудио или преобразуем в оптимальный формат
                audio_file_path = extract_audio_from_file(
                    original_file_path,
                    audio_file_path,
                    format=audio_format,
                    bitrate="128k",
                )
                logger.info(
                    f"Файл успешно преобразован в аудиоформат: {audio_file_path}"
                )
            except Exception as e:
                logger.error(f"Ошибка при преобразовании в аудиоформат: {str(e)}")
                transcript.status = "error"
                transcript.save()

                # Удаляем скачанный файл
                try:
                    os.remove(original_file_path)
                except Exception as e2:
                    logger.warning(
                        f"Не удалось удалить файл {original_file_path}: {str(e2)}"
                    )
                return False

            # Создаем директорию для чанков этого транскрипта
            transcript_chunks_dir = os.path.join(self.chunks_dir, str(transcript_id))
            os.makedirs(transcript_chunks_dir, exist_ok=True)

            # Получаем настройки для разбиения файла
            chunk_size_mb = settings.FILE_PROCESSING.get("CHUNK_SIZE_MB", 5)
            max_threads = settings.FILE_PROCESSING.get("MAX_THREADS", 4)

            # Разбиваем файл на чанки
            logger.info(
                f"Разбиение файла на чанки: {audio_file_path}, "
                f"размер чанка: {chunk_size_mb}MB, потоков: {max_threads}"
            )

            try:
                chunk_files = chunk_file(
                    input_file=audio_file_path,
                    output_dir=transcript_chunks_dir,
                    chunk_size_mb=chunk_size_mb,
                    max_threads=max_threads,
                )

                # Проверяем созданные чанки
                valid_chunks = []
                for chunk_path in chunk_files:
                    # Проверяем, что файл существует и не пустой
                    if os.path.exists(chunk_path) and os.path.getsize(chunk_path) > 0:
                        valid_chunks.append(chunk_path)
                    else:
                        logger.warning(f"Некорректный чанк: {chunk_path}")

                # Копируем первый и последний чанк в отдельную директорию для проверки
                check_dir = os.path.join(transcript_chunks_dir, "check")
                os.makedirs(check_dir, exist_ok=True)

                if valid_chunks:
                    # Копируем первый чанк для проверки
                    first_chunk = valid_chunks[0]
                    first_check = os.path.join(check_dir, os.path.basename(first_chunk))
                    shutil.copy2(first_chunk, first_check)

                    # Если есть больше одного чанка, копируем последний для проверки
                    if len(valid_chunks) > 1:
                        last_chunk = valid_chunks[-1]
                        last_check = os.path.join(
                            check_dir, os.path.basename(last_chunk)
                        )
                        shutil.copy2(last_chunk, last_check)

                # Сохраняем логи о успешном разбиении на чанки, но не меняем запись в БД
                logger.info(f"Файл успешно разбит на {len(valid_chunks)} чанков")
                logger.info(f"Чанки доступны для проверки в директории: {check_dir}")

                # Удаляем скачанный файл после обработки
                self._cleanup_original_file(original_file_path)

            except FileChunkerError as e:
                logger.error(f"Ошибка при разбиении файла: {str(e)}")
                transcript.status = "error"
                transcript.save()

                # Удаляем скачанный файл в случае ошибки
                self._cleanup_original_file(original_file_path)
                return False

            # Оставляем преобразованный аудиофайл для возможности проверки
            logger.info(f"Преобразованный аудиофайл сохранен: {audio_file_path}")
            return True

        except Exception as e:
            logger.error(
                f"Ошибка при обработке транскрипта {transcript_id}: {str(e)}",
                exc_info=True,
            )
            transcript.status = "error"
            transcript.save()

            # Очищаем временные файлы в случае ошибки
            self._cleanup_after_error(transcript_id, original_file_path)
            return False

    def validate_chunk(self, chunk_path):
        """
        Проверяет, что чанк является корректным аудиофайлом.

        Args:
            chunk_path (str): Путь к файлу чанка

        Returns:
            bool: True если чанк валидный, False в противном случае
        """
        try:
            if not os.path.exists(chunk_path):
                logger.warning(f"Файл чанка не существует: {chunk_path}")
                return False

            if os.path.getsize(chunk_path) == 0:
                logger.warning(f"Файл чанка пуст: {chunk_path}")
                return False

            # Проверка через ffprobe, что файл является корректным аудиофайлом
            cmd = [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                chunk_path,
            ]

            process = subprocess.run(
                cmd,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                check=False,
            )

            if process.returncode != 0:
                logger.warning(
                    f"Некорректный аудиофайл: {chunk_path}, ошибка: {process.stderr}"
                )
                return False

            return True
        except Exception as e:
            logger.error(f"Ошибка при проверке чанка {chunk_path}: {str(e)}")
            return False

    def _cleanup_original_file(self, file_path):
        """
        Удаляет оригинальный скачанный файл.

        Args:
            file_path (str): Путь к файлу для удаления
        """
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
                logger.debug(f"Удален оригинальный файл: {file_path}")
        except Exception as e:
            logger.warning(
                f"Не удалось удалить оригинальный файл {file_path}: {str(e)}"
            )

    def _cleanup_after_error(self, transcript_id, original_file_path=None):
        """
        Очищает временные файлы после ошибки обработки.

        Args:
            transcript_id: ID транскрипта
            original_file_path (str, optional): Путь к оригинальному файлу
        """
        logger.debug(
            f"Очистка временных файлов после ошибки для транскрипта {transcript_id}"
        )

        # Удаляем оригинальный файл если он существует
        if original_file_path and os.path.exists(original_file_path):
            try:
                os.remove(original_file_path)
                logger.debug(f"Удален оригинальный файл: {original_file_path}")
            except Exception as e:
                logger.warning(
                    f"Не удалось удалить оригинальный файл {original_file_path}: {str(e)}"
                )

        # Удаляем аудиофайл
        for ext in ["mp3", "wav", "ogg"]:
            audio_file = os.path.join(self.audio_dir, f"{transcript_id}.{ext}")
            if os.path.exists(audio_file):
                try:
                    os.remove(audio_file)
                    logger.debug(f"Удален аудиофайл: {audio_file}")
                except Exception as e:
                    logger.warning(
                        f"Не удалось удалить аудиофайл {audio_file}: {str(e)}"
                    )

        # Удаляем папку с чанками, если она существует
        chunks_dir = os.path.join(self.chunks_dir, str(transcript_id))
        if os.path.exists(chunks_dir) and os.path.isdir(chunks_dir):
            try:
                shutil.rmtree(chunks_dir)
                logger.debug(f"Удалена директория с чанками: {chunks_dir}")
            except Exception as e:
                logger.warning(
                    f"Не удалось удалить директорию с чанками {chunks_dir}: {str(e)}"
                )

    def cleanup_files(self, transcript_id=None, keep_check_files=True):
        """
        Очищает временные файлы для конкретного транскрипта или для всех транскриптов.

        Args:
            transcript_id (str, optional): ID транскрипта для очистки. Если None, очищаются все файлы.
            keep_check_files (bool): Сохранить проверочные файлы (первый и последний чанк)

        Returns:
            int: Количество байт, освобожденных на диске
        """
        total_cleaned = 0

        if transcript_id:
            logger.info(f"Очистка временных файлов для транскрипта {transcript_id}")

            # Очищаем оригинальный файл
            for filename in os.listdir(self.download_dir):
                if filename.startswith(str(transcript_id)):
                    file_path = os.path.join(self.download_dir, filename)
                    if os.path.exists(file_path):
                        size = os.path.getsize(file_path)
                        total_cleaned += size
                        try:
                            os.remove(file_path)
                            logger.debug(
                                f"Удален файл: {file_path}, размер: {size} байт"
                            )
                        except Exception as e:
                            logger.warning(
                                f"Не удалось удалить файл {file_path}: {str(e)}"
                            )

            # Очищаем аудиофайл
            for ext in ["mp3", "wav", "ogg"]:
                audio_file = os.path.join(self.audio_dir, f"{transcript_id}.{ext}")
                if os.path.exists(audio_file):
                    size = os.path.getsize(audio_file)
                    total_cleaned += size
                    try:
                        os.remove(audio_file)
                        logger.debug(
                            f"Удален аудиофайл: {audio_file}, размер: {size} байт"
                        )
                    except Exception as e:
                        logger.warning(
                            f"Не удалось удалить аудиофайл {audio_file}: {str(e)}"
                        )

            # Очищаем чанки
            chunks_dir = os.path.join(self.chunks_dir, str(transcript_id))
            if os.path.exists(chunks_dir) and os.path.isdir(chunks_dir):
                # Если нужно сохранить проверочные файлы
                if keep_check_files:
                    check_dir = os.path.join(chunks_dir, "check")
                    if os.path.exists(check_dir) and os.path.isdir(check_dir):
                        # Получаем список файлов в check директории
                        check_files = []
                        for root, _, files in os.walk(check_dir):
                            for f in files:
                                check_files.append(os.path.join(root, f))

                        # Удаляем все остальные файлы в директории чанков
                        for root, dirs, files in os.walk(chunks_dir):
                            if root != check_dir:
                                for f in files:
                                    file_path = os.path.join(root, f)
                                    if file_path not in check_files:
                                        if os.path.exists(file_path):
                                            size = os.path.getsize(file_path)
                                            total_cleaned += size
                                            try:
                                                os.remove(file_path)
                                                logger.debug(
                                                    f"Удален чанк: {file_path}, размер: {size} байт"
                                                )
                                            except Exception as e:
                                                logger.warning(
                                                    f"Не удалось удалить чанк {file_path}: {str(e)}"
                                                )
                else:
                    # Удаляем всю директорию
                    size = self._get_dir_size(chunks_dir)
                    total_cleaned += size
                    try:
                        shutil.rmtree(chunks_dir)
                        logger.debug(
                            f"Удалена директория с чанками: {chunks_dir}, размер: {size} байт"
                        )
                    except Exception as e:
                        logger.warning(
                            f"Не удалось удалить директорию с чанками {chunks_dir}: {str(e)}"
                        )
        else:
            # Если transcript_id не указан, очищаем все файлы старше определенного времени
            # Можно реализовать позже
            logger.warning(
                "Очистка всех временных файлов не реализована в классе TranscriptionWorker"
            )

        logger.info(f"Очищено {total_cleaned} байт временных файлов")
        return total_cleaned

    def _get_dir_size(self, path):
        """Возвращает размер директории в байтах"""
        if not os.path.exists(path):
            return 0

        total_size = 0
        for dirpath, dirnames, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                if os.path.exists(fp):
                    total_size += os.path.getsize(fp)

        return total_size
