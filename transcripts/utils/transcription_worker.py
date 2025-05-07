import concurrent.futures
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from django.conf import settings
from django.utils import timezone

from transcripts.models import Transcript
from transcripts.utils.storage import get_s3_file_url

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

        # AssemblyAI API параметры
        self.assemblyai_api_key = settings.ASSEMBLYAI_API_KEY
        self.assemblyai_base_url = "https://api.assemblyai.com/v2"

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
        Обрабатывает один транскрипт: получает URL из S3 и отправляет в AssemblyAI для транскрибации.

        Args:
            transcript: Объект транскрипта для обработки

        Returns:
            bool: True в случае успеха, False в случае ошибки
        """
        transcript_id = transcript.id
        transcript_name = transcript.name
        s3_key = transcript.s3_key

        try:
            # Получаем прямую ссылку на файл в S3 для передачи в AssemblyAI
            logger.info(f"Получение URL файла из S3: {s3_key}")
            s3_file_url = get_s3_file_url(s3_key)

            if not s3_file_url:
                logger.error(f"Не удалось получить URL файла из S3: {s3_key}")
                transcript.status = "error"
                transcript.error_message = "Не удалось получить URL файла из S3"
                transcript.save()
                return False

            logger.info(f"Успешно получен URL файла: {s3_file_url}")

            # Отправляем URL файла в AssemblyAI для транскрибации
            logger.info(f"Отправка URL файла в AssemblyAI для транскрибации: {s3_key}")
            try:
                transcription_result = self._send_to_assemblyai_by_url(
                    s3_file_url, transcript
                )

                if transcription_result:
                    # Обработка успешно завершена
                    transcript.status = "completed"
                    transcript.processing_completed_at = timezone.now()

                    # Сохраняем результат транскрибации
                    transcript.text = transcription_result.get("text", "")

                    # Получаем информацию о говорящих из utterances
                    utterances = transcription_result.get("utterances", [])
                    speakers = set()
                    for utterance in utterances:
                        speaker = utterance.get("speaker")
                        if speaker is not None:
                            speakers.add(speaker)

                    # Определяем общую длительность, язык и уверенность
                    audio_duration = transcription_result.get("audio_duration", 0)
                    language_code = transcription_result.get("language_code", "")
                    language_confidence = transcription_result.get(
                        "language_confidence", 0
                    )
                    confidence = transcription_result.get("confidence", 0)

                    # Сохраняем метаданные транскрибации
                    metadata = {
                        "utterances": utterances,  # Высказывания с информацией о говорящих
                        "words": transcription_result.get(
                            "words", []
                        ),  # Слова с таймкодами
                        "speakers_count": len(
                            speakers
                        ),  # Количество обнаруженных говорящих
                        "audio_duration": audio_duration,  # Длительность аудио в секундах
                        "language": {
                            "code": language_code,  # Код определенного языка
                            "confidence": language_confidence,  # Уверенность в определении языка
                        },
                        "confidence": confidence,  # Общая уверенность в транскрипции
                    }

                    transcript.metadata = json.dumps(metadata)
                    transcript.save()

                    # Сохраняем полный результат транскрипции в JSON-файл
                    self._save_transcription_result_to_json(
                        transcript_id, transcript_name, transcription_result
                    )

                    # Логирование результатов
                    logger.info(
                        f"Транскрипт {transcript_id} успешно транскрибирован через AssemblyAI"
                    )
                    logger.info(f"Определено говорящих: {len(speakers)}")
                    logger.info(
                        f"Язык: {language_code} (уверенность: {language_confidence:.2f})"
                    )
                    logger.info(f"Длительность аудио: {audio_duration:.2f} сек")
                    logger.info(f"Общая уверенность в транскрипции: {confidence:.2f}")

                else:
                    transcript.status = "error"
                    transcript.error_message = (
                        "Ошибка при транскрибации через AssemblyAI"
                    )
                    transcript.save()
                    return False

            except Exception as e:
                logger.error(f"Ошибка при отправке в AssemblyAI: {str(e)}")
                transcript.status = "error"
                transcript.error_message = f"Ошибка при отправке в AssemblyAI: {str(e)}"
                transcript.save()
                return False

            return True

        except Exception as e:
            logger.error(
                f"Ошибка при обработке транскрипта {transcript_id}: {str(e)}",
                exc_info=True,
            )
            transcript.status = "error"
            transcript.error_message = f"Непредвиденная ошибка: {str(e)}"
            transcript.save()
            return False

    def _send_to_assemblyai_by_url(self, file_url, transcript):
        """
        Отправляет URL аудиофайла в AssemblyAI для транскрибации.

        Args:
            file_url (str): URL аудиофайла
            transcript (Transcript): Объект транскрипта

        Returns:
            dict: Результат транскрибации или None в случае ошибки
        """
        if not self.assemblyai_api_key:
            logger.error("API ключ AssemblyAI не настроен")
            return None

        headers = {
            "authorization": self.assemblyai_api_key,
            "content-type": "application/json",
        }

        # Получаем настройки из конфигурации
        assemblyai_settings = getattr(settings, "ASSEMBLYAI_SETTINGS", {})

        # Формируем параметры транскрибации с использованием настроек из settings.py
        transcript_params = {
            "audio_url": file_url,  # Прямой URL к файлу в S3
            "punctuate": assemblyai_settings.get("PUNCTUATE", True),
            "format_text": assemblyai_settings.get("FORMAT_TEXT", True),
        }

        # Добавляем настройки языка
        language_detection = assemblyai_settings.get("LANGUAGE_DETECTION", True)
        language_code = assemblyai_settings.get("LANGUAGE_CODE", "")

        if language_detection:
            transcript_params["language_detection"] = True
            logger.info(f"Включено автоматическое определение языка")
        elif language_code:
            transcript_params["language_code"] = language_code
            logger.info(f"Установлен язык: {language_code}")

        # Добавляем настройки диаризации (определения говорящих)
        if assemblyai_settings.get("SPEAKER_LABELS", True):
            transcript_params["speaker_labels"] = True

            # Добавляем ожидаемое количество говорящих только если оно задано
            speakers_expected = assemblyai_settings.get("SPEAKERS_EXPECTED")
            if (
                speakers_expected is not None
                and isinstance(speakers_expected, int)
                and speakers_expected > 0
            ):
                transcript_params["speakers_expected"] = speakers_expected
                logger.info(
                    f"Включена диаризация с указанием количества говорящих: {speakers_expected}"
                )
            else:
                logger.info(
                    f"Включена диаризация с автоматическим определением количества говорящих"
                )

        # Выводим информацию о настройках транскрибации
        logger.info(f"Параметры транскрибации: {transcript_params}")

        # Отправляем запрос на создание задачи транскрибации
        endpoint = f"{self.assemblyai_base_url}/transcript"
        response = requests.post(endpoint, json=transcript_params, headers=headers)

        if response.status_code != 200:
            logger.error(f"Ошибка при создании задачи транскрибации: {response.text}")
            return None

        transcript_id = response.json().get("id")
        logger.info(f"Задача транскрибации создана: {transcript_id}")

        # Ждем завершения транскрибации
        polling_endpoint = f"{self.assemblyai_base_url}/transcript/{transcript_id}"

        while True:
            polling_response = requests.get(polling_endpoint, headers=headers)
            polling_response_json = polling_response.json()

            if polling_response_json["status"] == "completed":
                logger.info(f"Транскрибация завершена: {transcript_id}")

                # Логирование определенного языка
                detected_language = polling_response_json.get("language_code", "")
                if detected_language:
                    logger.info(f"Определен язык: {detected_language}")

                return polling_response_json
            elif polling_response_json["status"] == "error":
                error_message = polling_response_json.get("error", "Неизвестная ошибка")
                logger.error(f"Ошибка при транскрибации: {error_message}")
                return None

            logger.info(
                f"Транскрибация в процессе: {transcript_id}, статус: {polling_response_json['status']}"
            )
            time.sleep(10)  # Проверяем статус каждые 10 секунд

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

    def _save_transcription_result_to_json(
        self, transcript_id, transcript_name, transcription_result
    ):
        """
        Сохраняет полный результат транскрипции в JSON-файл.

        Args:
            transcript_id: ID транскрипта
            transcript_name: Название транскрипта
            transcription_result: Полный результат транскрипции от AssemblyAI
        """
        try:
            # Создаем директорию для результатов транскрипции, если она не существует
            results_dir = os.path.join(settings.BASE_DIR, "transcription_results")
            os.makedirs(results_dir, exist_ok=True)

            # Формируем имя файла на основе ID и названия транскрипта
            safe_name = "".join(
                [c if c.isalnum() or c in ["-", "_"] else "_" for c in transcript_name]
            )
            file_name = f"{transcript_id}_{safe_name}.json"
            file_path = os.path.join(results_dir, file_name)

            # Дополняем результат информацией о транскрипте для удобства
            result_with_info = {
                "transcript_id": str(transcript_id),
                "transcript_name": transcript_name,
                "processed_at": timezone.now().isoformat(),
                "result": transcription_result,
            }

            # Сохраняем результат в JSON-файл
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(result_with_info, f, ensure_ascii=False, indent=2)

            logger.info(f"Результат транскрипции сохранен в файл: {file_path}")

            # Создаем текстовый файл с только текстом для удобства
            text_file_path = os.path.join(
                results_dir, f"{transcript_id}_{safe_name}.txt"
            )
            with open(text_file_path, "w", encoding="utf-8") as f:
                # Заголовок с информацией
                f.write(f"Транскрипт: {transcript_name}\n")
                f.write(f"ID: {transcript_id}\n")
                f.write(
                    f"Дата обработки: {timezone.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                )
                f.write(
                    f"Язык: {transcription_result.get('language_code', 'не определен')}\n\n"
                )

                # Если есть utterances с информацией о говорящих, выводим структурированный текст
                utterances = transcription_result.get("utterances", [])
                if utterances:
                    for i, utterance in enumerate(utterances):
                        speaker = utterance.get("speaker", "Unknown")
                        text = utterance.get("text", "")
                        f.write(f"Говорящий {speaker}: {text}\n\n")
                else:
                    # Иначе просто текст транскрипции
                    f.write(transcription_result.get("text", ""))

            logger.info(f"Текст транскрипции сохранен в файл: {text_file_path}")

        except Exception as e:
            logger.error(
                f"Ошибка при сохранении результата транскрипции в JSON: {str(e)}"
            )
            # Продолжаем выполнение, так как это не критичная ошибка
