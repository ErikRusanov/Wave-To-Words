import concurrent.futures
import json
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import requests
from django.conf import settings
from django.utils import timezone

from config.utils.admin_notifications import send_transcript_error_email
from config.utils.user_notifications import send_transcription_completed_email
from config.utils.user_notifications import (
    send_transcription_error_email as send_user_transcription_error_email,
)
from transcripts.models import MinuteTransaction, Speaker, Transcript, TranscriptSegment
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

                    # Помечаем транскрипт как ошибочный и возвращаем минуты
                    try:
                        transcript.status = "error"
                        transcript.error_message = (
                            f"Критическая ошибка в воркере: {str(e)}"
                        )
                        transcript.processing_completed_at = timezone.now()
                        transcript.save()

                        # Отправляем уведомление администратору
                        send_transcript_error_email(
                            transcript, f"Критическая ошибка в воркере: {str(e)}"
                        )

                        # Отправляем уведомление пользователю об ошибке
                        try:
                            send_user_transcription_error_email(
                                transcript,
                                "Ошибка при обработке файла через сервис транскрибации",
                            )
                            logger.info(
                                f"Уведомление об ошибке транскрибации отправлено пользователю {transcript.user.email}"
                            )
                        except Exception as email_error:
                            logger.error(
                                f"Ошибка при отправке email пользователю об ошибке транскрибации: {str(email_error)}"
                            )

                        # Возвращаем минуты пользователю
                        self._refund_user_minutes(transcript)
                    except Exception as save_error:
                        logger.error(
                            f"Ошибка при сохранении статуса ошибки для транскрипта {transcript.id}: {str(save_error)}"
                        )

        logger.info(f"Параллельно обработано {count} транскрипт(ов)")
        return count

    def process_local_json(self, json_file_path):
        """
        Обрабатывает локальный JSON-файл с результатами транскрипции.
        Используется для тестирования без вызова AssemblyAI API.

        Args:
            json_file_path (str): Путь к JSON-файлу с результатами транскрипции

        Returns:
            bool: True в случае успеха, False в случае ошибки
        """
        try:
            # Проверяем существование файла
            if not os.path.exists(json_file_path):
                logger.error(f"Файл не найден: {json_file_path}")
                return False

            # Загружаем JSON-файл
            logger.info(f"Загрузка JSON-файла: {json_file_path}")
            with open(json_file_path, "r", encoding="utf-8") as f:
                json_data = json.load(f)

            # Извлекаем ID транскрипта из JSON
            transcript_id = json_data.get("transcript_id")
            if not transcript_id:
                logger.error(f"ID транскрипта не найден в JSON-файле: {json_file_path}")
                return False

            # Находим соответствующий транскрипт в базе данных
            try:
                transcript = Transcript.objects.get(id=uuid.UUID(transcript_id))
                logger.info(
                    f"Найден транскрипт в БД: {transcript.id} - {transcript.name}"
                )
            except Transcript.DoesNotExist:
                logger.error(f"Транскрипт с ID {transcript_id} не найден в базе данных")
                return False
            except ValueError:
                logger.error(f"Некорректный формат ID транскрипта: {transcript_id}")
                return False

            # Получаем результаты транскрипции из JSON
            transcription_result = json_data.get("result")
            if not transcription_result:
                logger.error(
                    f"Результаты транскрипции не найдены в JSON-файле: {json_file_path}"
                )
                return False

            # Создаем Speaker и TranscriptSegment на основе данных из JSON
            success = self._create_speakers_and_segments(
                transcript, transcription_result
            )

            if success:
                logger.info(
                    f"Локальный JSON-файл успешно обработан для транскрипта {transcript.id}"
                )
                return True
            else:
                logger.error(
                    f"Ошибка при обработке локального JSON-файла для транскрипта {transcript.id}"
                )

                # Помечаем транскрипт как ошибочный и возвращаем минуты
                transcript.status = "error"
                transcript.error_message = "Ошибка при обработке локального JSON-файла"
                transcript.processing_completed_at = timezone.now()
                transcript.save()

                # Отправляем уведомление администратору
                send_transcript_error_email(
                    transcript, "Ошибка при обработке локального JSON-файла"
                )

                # Отправляем уведомление пользователю об ошибке
                try:
                    send_user_transcription_error_email(
                        transcript,
                        "Ошибка при обработке файла через сервис транскрибации",
                    )
                    logger.info(
                        f"Уведомление об ошибке транскрибации отправлено пользователю {transcript.user.email}"
                    )
                except Exception as email_error:
                    logger.error(
                        f"Ошибка при отправке email пользователю об ошибке транскрибации: {str(email_error)}"
                    )

                # Возвращаем минуты пользователю
                self._refund_user_minutes(transcript)
                return False

        except Exception as e:
            logger.error(
                f"Непредвиденная ошибка при обработке локального JSON-файла: {str(e)}",
                exc_info=True,
            )

            # Если у нас есть transcript, помечаем его как ошибочный и возвращаем минуты
            try:
                if "transcript" in locals():
                    transcript.status = "error"
                    transcript.error_message = (
                        f"Критическая ошибка при обработке JSON: {str(e)}"
                    )
                    transcript.processing_completed_at = timezone.now()
                    transcript.save()

                    # Отправляем уведомление администратору
                    send_transcript_error_email(
                        transcript, f"Критическая ошибка при обработке JSON: {str(e)}"
                    )

                    # Отправляем уведомление пользователю об ошибке
                    try:
                        send_user_transcription_error_email(
                            transcript,
                            "Ошибка при обработке файла через сервис транскрибации",
                        )
                        logger.info(
                            f"Уведомление об ошибке транскрибации отправлено пользователю {transcript.user.email}"
                        )
                    except Exception as email_error:
                        logger.error(
                            f"Ошибка при отправке email пользователю об ошибке транскрибации: {str(email_error)}"
                        )

                    # Возвращаем минуты пользователю
                    self._refund_user_minutes(transcript)
            except Exception as save_error:
                logger.error(f"Ошибка при обработке ошибки JSON: {str(save_error)}")

            return False

    def _create_speakers_and_segments(self, transcript, transcription_result):
        """
        Создает записи Speaker и TranscriptSegment на основе данных транскрипции.

        Args:
            transcript (Transcript): Объект транскрипта
            transcription_result (dict): Результат транскрипции от AssemblyAI

        Returns:
            bool: True в случае успеха, False в случае ошибки
        """
        try:
            # Получаем utterances из результата транскрипции
            utterances = transcription_result.get("utterances", [])
            if not utterances:
                logger.warning(
                    f"Utterances не найдены в результате транскрипции для {transcript.id}"
                )
                return False

            # Получаем информацию о словах для определения времени начала и окончания сегментов
            words = transcription_result.get("words", [])
            if not words:
                logger.warning(
                    f"Words не найдены в результате транскрипции для {transcript.id}"
                )
                return False

            # Извлекаем уникальных спикеров
            unique_speakers = set()
            for utterance in utterances:
                speaker_id = utterance.get("speaker")
                if speaker_id:
                    unique_speakers.add(speaker_id)

            # Создаем словарь для соответствия идентификаторов спикеров в JSON и объектов Speaker
            speakers_map = {}

            # Проверяем, есть ли уже спикеры для этого транскрипта, и удаляем их
            existing_speakers = Speaker.objects.filter(transcript=transcript)
            if existing_speakers.exists():
                logger.info(
                    f"Удаление существующих спикеров для транскрипта {transcript.id}"
                )
                existing_speakers.delete()

            # Создаем спикеров в БД
            logger.info(
                f"Создание {len(unique_speakers)} спикеров для транскрипта {transcript.id}"
            )
            for i, speaker_id in enumerate(sorted(unique_speakers), 1):
                speaker = Speaker.objects.create(
                    transcript=transcript, name=f"Спикер {i}"
                )
                speakers_map[speaker_id] = speaker
                logger.info(
                    f"Создан спикер: {speaker.name} для идентификатора {speaker_id}"
                )

            # Удаляем существующие сегменты для этого транскрипта
            existing_segments = TranscriptSegment.objects.filter(
                speaker__transcript=transcript
            )
            if existing_segments.exists():
                logger.info(
                    f"Удаление существующих сегментов для транскрипта {transcript.id}"
                )
                existing_segments.delete()

            # Создаем сегменты для каждого utterance
            logger.info(f"Создание сегментов для транскрипта {transcript.id}")
            for utterance in utterances:
                speaker_id = utterance.get("speaker")
                text = utterance.get("text", "")

                if not speaker_id or not text:
                    continue

                # Находим соответствующего спикера
                speaker = speakers_map.get(speaker_id)
                if not speaker:
                    logger.warning(f"Спикер {speaker_id} не найден в словаре спикеров")
                    continue

                # Извлекаем время начала и окончания для этого utterance из слов
                start_seconds, end_seconds = self._get_utterance_time_range(
                    utterance, words
                )

                # Создаем сегмент
                TranscriptSegment.objects.create(
                    speaker=speaker,
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    text=text,
                )
                logger.info(
                    f"Создан сегмент для спикера {speaker.name}: {text[:30]}..."
                )

            logger.info(
                f"Создание спикеров и сегментов завершено для транскрипта {transcript.id}"
            )
            return True

        except Exception as e:
            logger.error(
                f"Ошибка при создании спикеров и сегментов: {str(e)}", exc_info=True
            )
            return False

    def _get_utterance_time_range(self, utterance, words):
        """
        Извлекает время начала и окончания для utterance из JSON.

        Args:
            utterance (dict): Utterance из результата транскрипции
            words (list): Список слов с временными метками (не используется в этой версии)

        Returns:
            tuple: (start_seconds, end_seconds)
        """
        # Получаем значения start и end непосредственно из utterance и конвертируем в секунды
        start_ms = utterance.get("start", 0)
        end_ms = utterance.get("end", 0)

        # Конвертируем миллисекунды в секунды
        start_seconds = start_ms / 1000
        end_seconds = end_ms / 1000

        speaker_id = utterance.get("speaker", "")
        text = utterance.get("text", "")[
            :50
        ]  # Берем первые 50 символов для логирования

        logger.info(
            f"Время для utterance спикера {speaker_id}: start={start_seconds:.2f}s, end={end_seconds:.2f}s. Текст: '{text}...'"
        )

        return start_seconds, end_seconds

    def _process_single_transcript(self, transcript):
        """
        Обрабатывает один транскрипт: получает URL из S3 и отправляет в AssemblyAI для транскрибации.

        Args:
            transcript: Объект транскрипта для обработки

        Returns:
            bool: True в случае успеха, False в случае ошибки
        """
        transcript_id = transcript.id
        transcript.name
        s3_key = transcript.s3_key

        try:
            # Получаем прямую ссылку на файл в S3 для передачи в AssemblyAI
            logger.info(f"Получение URL файла из S3: {s3_key}")
            s3_file_url = get_s3_file_url(s3_key)

            if not s3_file_url:
                logger.error(f"Не удалось получить URL файла из S3: {s3_key}")
                transcript.status = "error"
                transcript.error_message = "Не удалось получить URL файла из S3"
                transcript.processing_completed_at = timezone.now()
                transcript.save()

                # Возвращаем минуты пользователю
                self._refund_user_minutes(transcript)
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

                    # Отправляем уведомление пользователю об успешном завершении
                    try:
                        send_transcription_completed_email(transcript)
                        logger.info(
                            f"Уведомление об успешной транскрибации отправлено пользователю {transcript.user.email}"
                        )
                    except Exception as email_error:
                        logger.error(
                            f"Ошибка при отправке email пользователю об успешной транскрибации: {str(email_error)}"
                        )

                    # Создаем записи Speaker и TranscriptSegment на основе данных транскрипции
                    self._create_speakers_and_segments(transcript, transcription_result)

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
                    transcript.processing_completed_at = timezone.now()
                    transcript.save()

                    # Отправляем уведомление администратору
                    send_transcript_error_email(
                        transcript, "Ошибка при транскрибации через AssemblyAI"
                    )

                    # Отправляем уведомление пользователю об ошибке
                    try:
                        send_user_transcription_error_email(
                            transcript,
                            "Ошибка при обработке файла через сервис транскрибации",
                        )
                        logger.info(
                            f"Уведомление об ошибке транскрибации отправлено пользователю {transcript.user.email}"
                        )
                    except Exception as email_error:
                        logger.error(
                            f"Ошибка при отправке email пользователю об ошибке транскрибации: {str(email_error)}"
                        )

                    # Возвращаем минуты пользователю
                    self._refund_user_minutes(transcript)
                    return False

            except Exception as e:
                logger.error(f"Ошибка при отправке в AssemblyAI: {str(e)}")
                transcript.status = "error"
                transcript.error_message = f"Ошибка при отправке в AssemblyAI: {str(e)}"
                transcript.processing_completed_at = timezone.now()
                transcript.save()

                # Отправляем уведомление администратору
                send_transcript_error_email(
                    transcript, f"Ошибка при отправке в AssemblyAI: {str(e)}"
                )

                # Отправляем уведомление пользователю об ошибке
                try:
                    send_user_transcription_error_email(
                        transcript,
                        "Ошибка при обработке файла через сервис транскрибации",
                    )
                    logger.info(
                        f"Уведомление об ошибке транскрибации отправлено пользователю {transcript.user.email}"
                    )
                except Exception as email_error:
                    logger.error(
                        f"Ошибка при отправке email пользователю об ошибке транскрибации: {str(email_error)}"
                    )

                # Возвращаем минуты пользователю
                self._refund_user_minutes(transcript)
                return False

            return True

        except Exception as e:
            logger.error(
                f"Ошибка при обработке транскрипта {transcript_id}: {str(e)}",
                exc_info=True,
            )
            transcript.status = "error"
            transcript.error_message = f"Непредвиденная ошибка: {str(e)}"
            transcript.processing_completed_at = timezone.now()
            transcript.save()

            # Отправляем уведомление администратору
            send_transcript_error_email(transcript, f"Непредвиденная ошибка: {str(e)}")

            # Отправляем уведомление пользователю об ошибке
            try:
                send_user_transcription_error_email(
                    transcript, "Ошибка при обработке файла через сервис транскрибации"
                )
                logger.info(
                    f"Уведомление об ошибке транскрибации отправлено пользователю {transcript.user.email}"
                )
            except Exception as email_error:
                logger.error(
                    f"Ошибка при отправке email пользователю об ошибке транскрибации: {str(email_error)}"
                )

            # Возвращаем минуты пользователю
            self._refund_user_minutes(transcript)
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

    def _refund_user_minutes(self, transcript):
        """
        Возвращает минуты пользователю при ошибке транскрибации.

        Args:
            transcript (Transcript): Объект транскрипта
        """
        try:
            from django.contrib.auth import get_user_model

            get_user_model()

            # Проверяем, есть ли уже транзакция списания для этого транскрипта
            existing_transaction = MinuteTransaction.objects.filter(
                transcript=transcript, status="deducted"
            ).first()

            if not existing_transaction:
                logger.info(
                    f"Транзакция списания для транскрипта {transcript.id} не найдена, возврат не требуется"
                )
                return

            # Проверяем, не была ли уже сделана транзакция возврата
            refund_transaction = MinuteTransaction.objects.filter(
                transcript=transcript, status="refunded"
            ).first()

            if refund_transaction:
                logger.info(
                    f"Минуты для транскрипта {transcript.id} уже были возвращены, пропускаем"
                )
                return

            user = transcript.user
            refund_minutes = existing_transaction.amount

            # Возвращаем минуты пользователю
            user.minutes_left += refund_minutes
            user.save()

            # Создаем транзакцию возврата
            MinuteTransaction.objects.create(
                user=user,
                transcript=transcript,
                amount=refund_minutes,
                status="refunded",
            )

            logger.info(
                f"Автоматически возвращено {refund_minutes} минут пользователю {user.email} из-за ошибки транскрибации транскрипта {transcript.id}"
            )

        except Exception as refund_error:
            logger.error(
                f"Ошибка при возврате минут для транскрипта {transcript.id}: {str(refund_error)}",
                exc_info=True,
            )
