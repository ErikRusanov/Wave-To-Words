import json
import logging
import os
import tempfile
import threading
import time
import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import Speaker, Transcript, TranscriptSegment
from .utils.audio import extract_audio_from_file, get_audio_duration
from .utils.export import export_to_docx
from .utils.storage import check_s3_connection, generate_s3_key, upload_file_to_s3

# Настройка логирования
logger = logging.getLogger(__name__)

# Хранилище активных загрузок для отслеживания прогресса
# Ключ: upload_id, Значение: dict с данными о прогрессе
active_uploads = {}

# Хранилище временных файлов
# Ключ: upload_id, Значение: путь к временному файлу
temp_files = {}

# Dictionary to store active transcript processing
active_transcripts = {}

# Create your views here.


def home(request):
    """
    Домашняя страница сервиса
    """
    logger.debug("Запрос домашней страницы")

    context = {}

    if request.user.is_authenticated:
        # Get transcripts for the authenticated user
        transcripts = Transcript.objects.filter(user=request.user)
        context["transcripts"] = transcripts

    return render(request, "index.html", context)


@login_required
def upload_progress(request, upload_id):
    """
    Функция для отслеживания прогресса загрузки файла через SSE
    """
    try:
        logger.debug(f"Запрошен прогресс загрузки для upload_id: {upload_id}")

        # Проверяем, есть ли информация о данной загрузке
        if upload_id not in active_uploads:
            logger.warning(f"Информация о загрузке {upload_id} не найдена")
            # Инициализируем прогресс для данного ID
            active_uploads[upload_id] = {
                "s3_progress": 100,
                "total_progress": 100,
                "message": "Файл загружен, ожидает транскрипции",
                "status": "waiting_for_transcription",
            }
            logger.debug(
                f"Инициализирована информация для незафиксированной загрузки {upload_id}"
            )

        def event_stream():
            while True:
                # Проверяем, существует ли еще информация о загрузке
                if upload_id not in active_uploads:
                    logger.warning(f"Информация о загрузке {upload_id} была удалена")
                    yield f"data: {json.dumps({'progress': 100, 'message': 'Файл загружен, ожидает транскрипции', 'status': 'waiting_for_transcription'})}\n\n"
                    return

                # Формируем данные о текущем прогрессе
                progress_data = active_uploads[upload_id].copy()

                # Если загрузка завершена или прервана, получаем актуальный статус из БД
                if progress_data.get("s3_progress", 0) >= 100:
                    try:
                        # Пытаемся получить transcript_id из active_uploads
                        transcript_id = progress_data.get("transcript_id")

                        if transcript_id:
                            # Запрашиваем статус из базы данных
                            try:
                                transcript = Transcript.objects.get(id=transcript_id)
                                # Используем статус из базы данных
                                progress_data["status"] = transcript.status
                                logger.debug(
                                    f"Получен статус '{transcript.status}' из БД для transcript_id: {transcript_id}"
                                )
                            except Transcript.DoesNotExist:
                                logger.warning(
                                    f"Запись Transcript с id={transcript_id} не найдена в БД"
                                )
                                progress_data["status"] = (
                                    "completed"  # Используем значение по умолчанию
                                )
                            except Exception as e:
                                logger.error(
                                    f"Ошибка при получении статуса из БД: {str(e)}"
                                )
                                progress_data["status"] = (
                                    "completed"  # Используем значение по умолчанию
                                )
                        else:
                            logger.warning(
                                f"transcript_id не найден в active_uploads для {upload_id}"
                            )
                            # Если transcript_id не найден, используем значение по умолчанию
                            progress_data["status"] = "completed"
                    except Exception as e:
                        logger.error(f"Ошибка при обработке статуса загрузки: {str(e)}")
                        progress_data["status"] = (
                            "completed"  # Используем значение по умолчанию
                        )

                # Отправляем данные о прогрессе
                data_to_send = {
                    "progress": progress_data.get("total_progress", 0),
                    "message": progress_data.get("message", ""),
                    "status": progress_data.get("status", "queued"),
                }

                logger.debug(f"Отправляем данные о прогрессе: {data_to_send}")
                yield f"data: {json.dumps(data_to_send)}\n\n"

                time.sleep(1)  # Обновляем каждую секунду

                # Если загрузка завершена, закрываем соединение после отправки финального статуса
                if progress_data.get("s3_progress", 0) >= 100:
                    logger.debug(
                        f"Загрузка {upload_id} завершена, закрываем SSE соединение"
                    )
                    # Удаляем информацию о загрузке через 5 секунд после завершения
                    # (для возможности получения статуса при обновлении страницы)
                    timer = threading.Timer(
                        5, lambda: active_uploads.pop(upload_id, None)
                    )
                    timer.daemon = True
                    timer.start()
                    return

        # Возвращаем поток событий
        response = StreamingHttpResponse(
            event_stream(), content_type="text/event-stream"
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response

    except Exception as e:
        logger.error(
            f"Ошибка при обработке прогресса загрузки: {str(e)}", exc_info=True
        )
        return JsonResponse({"error": str(e)}, status=500)


def update_upload_progress(upload_id, s3_progress, total_progress, message=None):
    """
    Обновляет информацию о прогрессе загрузки
    """
    if upload_id not in active_uploads:
        active_uploads[upload_id] = {}

    # Масштабируем прогресс S3 от 80% до 100%
    scaled_progress = 80 + (s3_progress * 0.2)  # от 80% до 100%

    active_uploads[upload_id].update(
        {
            "s3_progress": s3_progress,
            "total_progress": scaled_progress,
            "message": message or f"Загрузка в хранилище: {s3_progress}%",
        }
    )
    logger.debug(
        f"Прогресс загрузки {upload_id}: S3={s3_progress}%, Общий={scaled_progress:.1f}%"
    )


def mark_upload_completed(upload_id):
    """
    Отмечает загрузку как завершенную
    """
    if upload_id in active_uploads:
        active_uploads[upload_id]["completed"] = True
        active_uploads[upload_id]["s3_progress"] = 100
        active_uploads[upload_id]["total_progress"] = 100
        active_uploads[upload_id]["message"] = "Файл загружен, ожидает транскрипции"
        active_uploads[upload_id]["status"] = "waiting_for_transcription"
        logger.debug(
            f"Загрузка {upload_id} отмечена как завершенная, статус: waiting_for_transcription"
        )


def process_file_in_background(
    temp_file_path,
    original_filename,
    content_type,
    file_size,
    s3_key,
    upload_id,
    transcript_id,
    user_email,
):
    """
    Функция обработки файла в фоновом режиме
    """
    try:
        logger.debug(f"Начало фоновой загрузки файла в S3 с ID: {upload_id}")

        # Обновляем статус для клиента
        active_uploads[upload_id].update(
            {
                "s3_progress": 0,
                "total_progress": 50,
                "message": "Извлекаем аудио...",
            }
        )

        # Извлекаем аудио из видео или оптимизируем аудио
        audio_extension = ".mp3"  # По умолчанию используем формат mp3
        audio_file_path = os.path.join(
            os.path.dirname(temp_file_path),
            f"{os.path.splitext(os.path.basename(temp_file_path))[0]}_audio{audio_extension}",
        )

        logger.debug(f"Извлечение аудио из файла: {temp_file_path} в {audio_file_path}")

        # Обновляем прогресс до 60%
        active_uploads[upload_id].update(
            {"total_progress": 60, "message": "Оптимизация аудио для распознавания..."}
        )

        # Имитируем прогресс во время извлечения аудио
        # Запускаем фоновый поток для обновления прогресса
        extraction_completed = [
            False
        ]  # Используем список для изменения значения из потока

        def update_extraction_progress():
            current = 60
            while not extraction_completed[0] and current < 75:
                time.sleep(0.5)  # Обновление каждые 0.5 секунд
                current += 1
                active_uploads[upload_id].update(
                    {
                        "total_progress": current,
                        "message": "Оптимизация аудио для распознавания...",
                    }
                )

        # Запускаем поток для обновления прогресса
        progress_thread = threading.Thread(target=update_extraction_progress)
        progress_thread.daemon = True
        progress_thread.start()

        try:
            # Выполняем извлечение аудио
            extracted_file_path = extract_audio_from_file(
                temp_file_path,
                audio_file_path,
                format="mp3",
                bitrate="96k",  # Достаточный битрейт для хорошего качества распознавания
            )

            # Отмечаем, что извлечение завершено
            extraction_completed[0] = True

            # Получаем размер исходного и сжатого файла для логов
            try:
                original_size = os.path.getsize(temp_file_path) / (1024 * 1024)
                compressed_size = os.path.getsize(extracted_file_path) / (1024 * 1024)
                compression_ratio = (
                    original_size / compressed_size if compressed_size > 0 else 0
                )
                logger.info(
                    f"Аудио преобразовано: с {original_size:.2f} МБ до {compressed_size:.2f} МБ (сжатие {compression_ratio:.2f}x)"
                )
            except Exception as e:
                logger.warning(f"Не удалось рассчитать степень сжатия: {str(e)}")

            logger.info(f"Аудио успешно извлечено: {extracted_file_path}")

            # Обновление сообщения до финального 80% перед загрузкой в S3
            active_uploads[upload_id].update(
                {
                    "s3_progress": 0,
                    "total_progress": 80,
                    "message": f"Аудио подготовлено, загрузка в хранилище...",
                }
            )
        except Exception as e:
            # Отмечаем, что извлечение завершено с ошибкой
            extraction_completed[0] = True
            logger.error(f"Ошибка при извлечении аудио: {str(e)}")
            raise

        # Открываем извлеченный аудиофайл для загрузки в S3
        with open(extracted_file_path, "rb") as file_obj:
            # Создаем объект, похожий на InMemoryUploadedFile из Django
            class FileWrapper:
                def __init__(self, file_obj, name, content_type, size):
                    self.file = file_obj
                    self.name = name
                    self.content_type = content_type
                    self.size = size

                def read(self, *args, **kwargs):
                    return self.file.read(*args, **kwargs)

                def seek(self, *args, **kwargs):
                    return self.file.seek(*args, **kwargs)

            # Получаем размер извлеченного файла
            file_obj.seek(0, os.SEEK_END)
            extracted_file_size = file_obj.tell()
            file_obj.seek(0)

            # Оборачиваем файловый объект
            wrapped_file = FileWrapper(
                file_obj,
                os.path.basename(extracted_file_path),
                "audio/mpeg",  # Для MP3 формата
                extracted_file_size,
            )

            # Загружаем файл в S3
            upload_file_to_s3(
                wrapped_file,
                s3_key,
                on_progress=update_upload_progress,
                upload_id=upload_id,
            )

        logger.info(f"Файл успешно загружен в S3 с ID: {upload_id}")

        # Очищаем временные файлы
        try:
            if os.path.exists(temp_file_path):
                os.unlink(temp_file_path)
                logger.debug(f"Временный файл {temp_file_path} удален")

            if os.path.exists(extracted_file_path):
                os.unlink(extracted_file_path)
                logger.debug(f"Извлеченный аудиофайл {extracted_file_path} удален")

            # Удаляем запись о временном файле
            if upload_id in temp_files:
                del temp_files[upload_id]
        except Exception as e:
            logger.warning(f"Ошибка при удалении временного файла: {str(e)}")

        # Отмечаем загрузку как завершенную
        mark_upload_completed(upload_id)

        # Обновляем статус в базе данных
        transcript = Transcript.objects.get(id=transcript_id)
        if transcript.status == "error":
            logger.warning(
                f"Транскрипт {transcript_id} был помечен как ошибочный, но загрузка в S3 успешна"
            )
        # Устанавливаем статус "waiting_for_transcription" после успешной загрузки
        transcript.status = "waiting_for_transcription"
        transcript.save()
        logger.info(
            f"Статус записи в БД {transcript_id} обновлен на 'waiting_for_transcription'"
        )

        logger.info(f"Фоновая загрузка для пользователя {user_email} завершена успешно")
    except Exception as e:
        logger.error(f"Ошибка при фоновой загрузке файла: {str(e)}", exc_info=True)

        # Очищаем временный файл в случае ошибки
        try:
            if os.path.exists(temp_file_path):
                os.unlink(temp_file_path)
                logger.debug(f"Временный файл {temp_file_path} удален после ошибки")

            # Проверяем существование извлеченного аудиофайла
            audio_extension = ".mp3"
            audio_file_path = os.path.join(
                os.path.dirname(temp_file_path),
                f"{os.path.splitext(os.path.basename(temp_file_path))[0]}_audio{audio_extension}",
            )

            if os.path.exists(audio_file_path):
                os.unlink(audio_file_path)
                logger.debug(
                    f"Извлеченный аудиофайл {audio_file_path} удален после ошибки"
                )

            # Удаляем запись о временном файле
            if upload_id in temp_files:
                del temp_files[upload_id]
        except Exception as cleanup_error:
            logger.warning(
                f"Ошибка при удалении временного файла после ошибки: {str(cleanup_error)}"
            )

        # Обновляем информацию о загрузке в случае ошибки
        if upload_id in active_uploads:
            active_uploads[upload_id].update(
                {"status": "error", "message": f"Ошибка загрузки: {str(e)}"}
            )

        # Обновляем статус в базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()
            logger.info(f"Статус записи в БД {transcript_id} обновлен на 'error'")

            # Находим пользователя и возвращаем ему минуты
            from django.contrib.auth import get_user_model

            User = get_user_model()

            try:
                user = User.objects.get(email=user_email)
                audio_duration_minutes = transcript.audio_duration_seconds / 60
                refund_minutes = int(audio_duration_minutes) + 1  # Округляем вверх

                user.minutes_left += refund_minutes
                user.save()
                logger.info(
                    f"Автоматически возвращено {refund_minutes} минут пользователю {user_email} из-за ошибки транскрипции"
                )
            except User.DoesNotExist:
                logger.error(
                    f"Не удалось найти пользователя {user_email} для возврата минут"
                )
            except Exception as refund_error:
                logger.error(f"Ошибка при возврате минут: {str(refund_error)}")

        except Exception as db_error:
            logger.error(f"Ошибка при обновлении статуса в БД: {str(db_error)}")


@login_required
def upload_file(request):
    """
    Страница для загрузки аудио/видео файлов.
    """
    logger.debug(
        f"Запрос страницы загрузки файлов от пользователя {request.user.email}"
    )

    if request.method == "POST":
        logger.info(
            f"Начало обработки POST-запроса от пользователя {request.user.email}"
        )

        file = request.FILES.get("file")
        if not file:
            logger.warning("Запрос без файла")
            return JsonResponse({"error": "Файл не найден"}, status=400)

        # Логируем информацию о файле для отладки
        logger.info(
            f"Получен файл: '{file.name}', размер: {file.size} байт, тип: {file.content_type}"
        )

        # Проверка на допустимый тип файла
        accepted_types = ["audio/", "video/"]
        if not any(file.content_type.startswith(t) for t in accepted_types):
            error_msg = f"Недопустимый тип файла: {file.content_type}. Поддерживаются только аудио и видео файлы."
            logger.warning(error_msg)
            return JsonResponse({"error": error_msg}, status=400)

        # Проверяем соединение с S3 перед загрузкой
        logger.debug("Проверка соединения с S3")
        s3_connected, s3_message = check_s3_connection()
        if not s3_connected:
            logger.error(f"Ошибка S3: {s3_message}")
            return JsonResponse(
                {"error": f"Ошибка подключения к хранилищу: {s3_message}"}, status=500
            )
        logger.debug(f"Соединение с S3 установлено: {s3_message}")

        # Генерируем уникальный S3 ключ
        user_email = request.user.email
        file_id, s3_key = generate_s3_key(user_email, file.name)
        logger.info(f"Сгенерированный S3 ключ: {s3_key}")

        # Проверяем есть ли ID загрузки от клиента
        client_upload_id = request.POST.get("client_upload_id")

        # Создаем уникальный идентификатор для отслеживания прогресса загрузки
        upload_id = client_upload_id or str(uuid.uuid4())
        logger.debug(
            f"ID загрузки: {upload_id} (от клиента: {'да' if client_upload_id else 'нет'})"
        )

        # Инициализируем запись о прогрессе
        active_uploads[upload_id] = {
            "s3_progress": 0,
            "total_progress": 20,  # Начинаем с 20%, остальные этапы: определение длительности (до 50), оптимизация аудио (50-80), загрузка в хранилище (80-100)
            "message": "Определение длительности файла...",
        }

        transcript = None
        temp_file_path = None

        try:
            # Определяем длительность аудио
            logger.debug(f"Получение длительности аудио для файла {file.name}")
            file.seek(0)  # Возвращаем указатель файла на начало
            audio_duration = get_audio_duration(file)
            logger.info(f"Определена длительность аудио: {audio_duration} секунд")

            # Обновляем прогресс после определения длительности
            active_uploads[upload_id].update(
                {
                    "s3_progress": 0,  # Еще не начали загрузку в S3
                    "total_progress": 50,  # Определили длительность, переходим к оптимизации аудио
                    "message": "Файл обработан, начинаем оптимизацию...",
                }
            )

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
                audio_duration_seconds=int(audio_duration),
                status="waiting_for_transcription",  # Явно указываем статус
            )
            logger.info(
                f"Создана запись в БД с ID: {transcript.id} со статусом 'waiting_for_transcription'"
            )

            # Сохраняем transcript_id в active_uploads для использования в SSE
            active_uploads[upload_id]["transcript_id"] = str(transcript.id)
            logger.debug(
                f"Добавлен transcript_id {transcript.id} в active_uploads для {upload_id}"
            )

            # Сохраняем файл во временное хранилище перед запуском фонового потока
            # Создаем временный файл с правильным расширением
            file_extension = os.path.splitext(file.name)[1]
            fd, temp_file_path = tempfile.mkstemp(suffix=file_extension)

            logger.debug(f"Создан временный файл: {temp_file_path}")

            # Копируем содержимое файла во временный файл
            with os.fdopen(fd, "wb") as temp_file:
                file.seek(0)  # Возвращаем указатель файла на начало
                for chunk in file.chunks():
                    temp_file.write(chunk)

            # Сохраняем путь к временному файлу
            temp_files[upload_id] = temp_file_path
            logger.debug(f"Файл скопирован во временное хранилище: {temp_file_path}")

            # Подготавливаем данные для ответа до начала загрузки в S3
            response_data = {
                "id": str(transcript.id),
                "name": transcript.name,
                "file_size_bytes": transcript.file_size_bytes,
                "audio_duration_seconds": transcript.audio_duration_seconds,
                "status": transcript.status,
                "s3_key": transcript.s3_key,
                "upload_id": upload_id,
                "redirect_url": f"/transcripts/{transcript.id}/",
            }

            # Обновляем сообщение о прогрессе
            active_uploads[upload_id]["message"] = "Начало загрузки в хранилище..."

            # Запускаем загрузку файла в S3 в отдельном потоке
            upload_thread = threading.Thread(
                target=process_file_in_background,
                args=(
                    temp_file_path,
                    file.name,
                    file.content_type,
                    file.size,
                    s3_key,
                    upload_id,
                    transcript.id,
                    request.user.email,
                ),
            )
            upload_thread.daemon = (
                True  # Делаем поток демоном, чтобы он не блокировал завершение процесса
            )
            upload_thread.start()

            logger.info(
                f"Запущена фоновая загрузка файла в S3 для пользователя {request.user.email}"
            )
            logger.debug(f"Отправка ответа с данными: {response_data}")

            # Возвращаем успешный ответ немедленно, не дожидаясь завершения загрузки в S3
            return JsonResponse(response_data)

        except Exception as e:
            # В случае ошибки при обработке запроса
            error_message = f"Ошибка при обработке запроса: {str(e)}"
            logger.error(error_message, exc_info=True)

            # Очищаем временный файл если он был создан
            if temp_file_path and os.path.exists(temp_file_path):
                try:
                    os.unlink(temp_file_path)
                    logger.debug(f"Временный файл {temp_file_path} удален после ошибки")
                except Exception as cleanup_error:
                    logger.warning(
                        f"Ошибка при удалении временного файла: {str(cleanup_error)}"
                    )

            if transcript:
                logger.debug(f"Обновление статуса записи {transcript.id} на 'error'")
                transcript.status = "error"
                transcript.save()
                logger.info(f"Статус записи в БД обновлен на 'error'")

            # Обновляем информацию о прогрессе загрузки
            if upload_id in active_uploads:
                active_uploads[upload_id].update(
                    {"status": "error", "message": error_message}
                )

            logger.warning(
                f"Отправка ответа об ошибке пользователю {request.user.email}"
            )
            return JsonResponse(
                {"error": error_message, "upload_id": upload_id}, status=500
            )

    # GET-запрос
    logger.debug(
        f"Отображение страницы загрузки файла для пользователя {request.user.email}"
    )
    return render(request, "upload.html")


def transcript_detail(request, transcript_id):
    """
    Страница просмотра информации о транскрипте
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Get the S3 URL from settings and form the complete download URL
        s3_url = getattr(settings, "AWS_S3_ENDPOINT_URL", "")
        s3_bucket = getattr(settings, "AWS_STORAGE_BUCKET_NAME", "uploads")

        # Remove trailing slash if exists
        if s3_url.endswith("/"):
            s3_url = s3_url[:-1]

        # Remove leading slash from s3_key if exists
        s3_key = transcript.s3_key
        if s3_key.startswith("/"):
            s3_key = s3_key[1:]

        # Формируем полную ссылку для скачивания
        download_url = f"{s3_url}/{s3_bucket}/{s3_key}"

        # Форматируем размер файла
        file_size = None
        if transcript.file_size_bytes:
            if transcript.file_size_bytes > 1024 * 1024:
                file_size = f"{transcript.file_size_bytes / (1024 * 1024):.2f} МБ"
            else:
                file_size = f"{transcript.file_size_bytes / 1024:.2f} КБ"

        # Форматируем длительность аудио
        audio_duration = None
        if transcript.audio_duration_seconds:
            hours = transcript.audio_duration_seconds // 3600
            minutes = (transcript.audio_duration_seconds % 3600) // 60
            seconds = transcript.audio_duration_seconds % 60

            if hours > 0:
                audio_duration = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            else:
                audio_duration = f"{minutes:02d}:{seconds:02d}"

        context = {
            "transcript": transcript,
            "download_url": download_url,
            "file_size": file_size,
            "audio_duration": audio_duration,
        }

        # Если статус транскрипта "Завершено", добавляем информацию о спикерах и транскрипте
        if transcript.status == "completed":
            # Получаем всех спикеров для данного транскрипта
            speakers = transcript.speakers.all()

            # Изменяем структуру данных для более простого доступа в шаблоне
            speaker_data = []

            # Создаем плоский список всех сегментов для нового интерфейса
            all_segments = []

            # Для каждого спикера получаем его сегменты и сортируем их по времени начала
            for speaker in speakers:
                segments = speaker.segments.all().order_by("start_seconds")

                # Форматируем время начала и окончания для каждого сегмента
                formatted_segments = []
                for segment in segments:
                    # Форматируем время начала
                    start_minutes = int(segment.start_seconds // 60)
                    start_seconds = int(segment.start_seconds % 60)
                    start_time = f"{start_minutes:02d}:{start_seconds:02d}"

                    # Форматируем время окончания
                    end_minutes = int(segment.end_seconds // 60)
                    end_seconds = int(segment.end_seconds % 60)
                    end_time = f"{end_minutes:02d}:{end_seconds:02d}"

                    segment_data = {
                        "id": segment.id,
                        "start_time": start_time,
                        "end_time": end_time,
                        "text": segment.text,
                        "start_seconds": segment.start_seconds,
                        "end_seconds": segment.end_seconds,
                        "speaker": speaker,
                    }

                    formatted_segments.append(segment_data)
                    all_segments.append(segment_data)

                speaker_data.append(
                    {
                        "id": speaker.id,
                        "name": speaker.name,
                        "segments": formatted_segments,
                    }
                )

            # Сортируем все сегменты по времени начала
            all_segments.sort(key=lambda x: x["start_seconds"])

            # Добавляем информацию о спикерах и сегментах в контекст
            context["speakers"] = speakers
            context["speaker_data"] = speaker_data
            context["segments"] = all_segments

        return render(request, "transcript_detail.html", context)
    except Transcript.DoesNotExist:
        logger.warning(f"Транскрипт с ID {transcript_id} не найден")
        raise Http404(f"Транскрипт с ID {transcript_id} не найден")
    except Exception as e:
        logger.error(f"Ошибка при получении транскрипта: {str(e)}", exc_info=True)
        # Для 500 ошибки нужно просто пробросить исключение выше
        raise


def delete_transcript(request, transcript_id):
    """
    Удаление транскрипта
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Only the owner can delete their transcript
        if request.user.is_authenticated and request.user == transcript.user:
            # Check if the transcript is in a state that allows deletion
            allowed_statuses = ["waiting_for_transcription", "completed", "error"]
            if transcript.status not in allowed_statuses:
                logger.warning(
                    f"Попытка удаления транскрипта {transcript_id} в запрещенном статусе '{transcript.status}'"
                )
                return render(
                    request,
                    "index.html",
                    {
                        "messages": [
                            {
                                "tags": "danger",
                                "message": "Невозможно удалить транскрипт в статусе обработки. Дождитесь завершения",
                            }
                        ]
                    },
                )

            # Store the name for the confirmation message
            transcript_name = transcript.name

            # Delete the transcript (signals will handle S3 file deletion)
            transcript.delete()

            logger.info(
                f"Транскрипт {transcript_id} успешно удален пользователем {request.user}"
            )

            return render(
                request,
                "index.html",
                {
                    "messages": [
                        {
                            "tags": "success",
                            "message": f'Транскрипт "{transcript_name}" успешно удален.',
                        }
                    ]
                },
            )
        else:
            logger.warning(
                f"Попытка несанкционированного удаления транскрипта {transcript_id}"
            )
            raise PermissionDenied("У вас нет прав для удаления этого транскрипта")

    except Transcript.DoesNotExist:
        logger.warning(
            f"Транскрипт с ID {transcript_id} не найден при попытке удаления"
        )
        raise Http404(f"Транскрипт с ID {transcript_id} не найден")
    except Exception as e:
        if isinstance(e, PermissionDenied):
            raise
        logger.error(f"Ошибка при удалении транскрипта: {str(e)}", exc_info=True)
        raise


def handler404(request, exception):
    """
    Обработчик ошибки 404 (страница не найдена)
    """
    return render(request, "404.html", status=404)


def handler500(request):
    """
    Обработчик ошибки 500 (внутренняя ошибка сервера)
    """
    return render(request, "500.html", status=500)


@login_required
@require_http_methods(["PATCH", "OPTIONS"])
def update_transcript(request, transcript_id):
    """
    Обновление данных транскрипта
    """
    # Обработка OPTIONS запроса для предварительной проверки CORS
    if request.method == "OPTIONS":
        response = JsonResponse({"status": "ok"})
        response["Allow"] = "PATCH, OPTIONS"
        return response

    try:
        # Получаем данные из тела запроса
        data = json.loads(request.body)

        # Получаем транскрипт
        transcript = Transcript.objects.get(id=transcript_id)

        # Проверяем, что пользователь имеет право изменять этот транскрипт
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкционированного изменения транскрипта {transcript_id}"
            )
            return JsonResponse(
                {"error": "У вас нет прав для изменения этого транскрипта"}, status=403
            )

        # Обновляем имя, если оно предоставлено
        if "name" in data:
            transcript.name = data["name"]
            logger.info(f"Имя транскрипта {transcript_id} изменено на '{data['name']}'")

        # Обновляем статус, если он предоставлен и валиден
        if "status" in data:
            valid_statuses = [
                "waiting_for_transcription",
                "queued",
                "processing",
                "completed",
                "error",
            ]
            if data["status"] in valid_statuses:
                transcript.status = data["status"]
                logger.info(
                    f"Статус транскрипта {transcript_id} изменен на '{data['status']}'"
                )
            else:
                logger.warning(
                    f"Попытка установить недопустимый статус '{data['status']}' для транскрипта {transcript_id}"
                )
                return JsonResponse(
                    {"error": f"Недопустимый статус: {data['status']}"}, status=400
                )

        # Сохраняем изменения
        transcript.save()

        # Возвращаем обновленные данные
        return JsonResponse(
            {
                "id": str(transcript.id),
                "name": transcript.name,
                "status": transcript.status,
                "success": True,
            }
        )

    except Transcript.DoesNotExist:
        logger.warning(
            f"Транскрипт с ID {transcript_id} не найден при попытке обновления"
        )
        return JsonResponse(
            {"error": f"Транскрипт с ID {transcript_id} не найден"}, status=404
        )
    except json.JSONDecodeError:
        logger.warning(
            f"Неверный формат JSON в запросе на обновление транскрипта {transcript_id}"
        )
        return JsonResponse({"error": "Неверный формат данных"}, status=400)
    except Exception as e:
        logger.error(f"Ошибка при обновлении транскрипта: {str(e)}", exc_info=True)
        return JsonResponse(
            {"error": f"Ошибка при обновлении транскрипта: {str(e)}"}, status=500
        )


def export_transcript_docx(request, transcript_id):
    """
    Экспортирует транскрипт в формат .docx и возвращает его для скачивания
    """
    try:
        # Получаем транскрипт
        transcript = Transcript.objects.get(id=transcript_id)

        # Проверяем, завершена ли обработка транскрипта
        if transcript.status != "completed":
            logger.warning(
                f"Попытка экспорта незавершенного транскрипта {transcript_id}"
            )
            return JsonResponse(
                {"error": "Нельзя экспортировать незавершенный транскрипт"}, status=400
            )

        # Генерируем документ и возвращаем его для скачивания
        logger.info(f"Экспорт транскрипта {transcript_id} в формат .docx")
        return export_to_docx(transcript_id)

    except Transcript.DoesNotExist:
        logger.warning(
            f"Транскрипт с ID {transcript_id} не найден при попытке экспорта"
        )
        raise Http404(f"Транскрипт с ID {transcript_id} не найден")
    except Exception as e:
        logger.error(f"Ошибка при экспорте транскрипта: {str(e)}", exc_info=True)
        return JsonResponse({"error": "Произошла ошибка при экспорте"}, status=500)


@require_http_methods(["PATCH", "OPTIONS"])
def update_speaker(request, speaker_id):
    """
    Обновление имени спикера
    """
    # Обработка OPTIONS запроса для предварительной проверки CORS
    if request.method == "OPTIONS":
        response = JsonResponse({"status": "ok"})
        response["Allow"] = "PATCH, OPTIONS"
        # Добавляем CORS заголовки
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "PATCH, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type, X-CSRFToken"
        return response

    try:
        # Получаем данные из тела запроса
        data = json.loads(request.body)

        # Получаем спикера
        speaker = Speaker.objects.get(id=speaker_id)

        # Обновляем имя, если оно предоставлено
        if "name" in data:
            old_name = speaker.name
            speaker.name = data["name"]
            logger.info(
                f"Имя спикера {speaker_id} изменено с '{old_name}' на '{data['name']}'"
            )
            speaker.save()

            response = JsonResponse(
                {"id": str(speaker.id), "name": speaker.name, "success": True}
            )
            # Добавляем CORS заголовки в ответ
            return response
        else:
            response = JsonResponse(
                {"error": "Имя спикера не предоставлено"}, status=400
            )
            return response

    except Speaker.DoesNotExist:
        logger.warning(f"Спикер с ID {speaker_id} не найден при попытке обновления")
        response = JsonResponse(
            {"error": f"Спикер с ID {speaker_id} не найден"}, status=404
        )
        return response
    except json.JSONDecodeError:
        logger.warning(
            f"Неверный формат JSON в запросе на обновление спикера {speaker_id}"
        )
        response = JsonResponse({"error": "Неверный формат данных"}, status=400)
        return response
    except Exception as e:
        logger.error(f"Ошибка при обновлении спикера: {str(e)}", exc_info=True)
        response = JsonResponse(
            {"error": f"Ошибка при обновлении спикера: {str(e)}"}, status=500
        )
        return response


@require_http_methods(["PATCH", "OPTIONS"])
def update_segment(request, segment_id):
    """
    Обновление текста сегмента транскрипта
    """
    # Обработка OPTIONS запроса для предварительной проверки CORS
    if request.method == "OPTIONS":
        response = JsonResponse({"status": "ok"})
        response["Allow"] = "PATCH, OPTIONS"
        # Добавляем CORS заголовки
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "PATCH, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type, X-CSRFToken"
        return response

    try:
        # Получаем данные из тела запроса
        data = json.loads(request.body)

        # Получаем сегмент
        segment = TranscriptSegment.objects.get(id=segment_id)

        # Обновляем текст, если он предоставлен
        if "text" in data:
            old_text = segment.text
            segment.text = data["text"]
            # Логируем только первые 50 символов текста для краткости
            logger.info(
                f"Текст сегмента {segment_id} изменен с '{old_text[:50]}...' на '{data['text'][:50]}...'"
            )
            segment.save()

            response = JsonResponse(
                {"id": str(segment.id), "text": segment.text, "success": True}
            )
            # Добавляем CORS заголовки в ответ
            response["Access-Control-Allow-Origin"] = "*"
            return response
        else:
            response = JsonResponse(
                {"error": "Текст сегмента не предоставлен"}, status=400
            )
            response["Access-Control-Allow-Origin"] = "*"
            return response

    except TranscriptSegment.DoesNotExist:
        logger.warning(f"Сегмент с ID {segment_id} не найден при попытке обновления")
        response = JsonResponse(
            {"error": f"Сегмент с ID {segment_id} не найден"}, status=404
        )
        response["Access-Control-Allow-Origin"] = "*"
        return response
    except json.JSONDecodeError:
        logger.warning(
            f"Неверный формат JSON в запросе на обновление сегмента {segment_id}"
        )
        response = JsonResponse({"error": "Неверный формат данных"}, status=400)
        response["Access-Control-Allow-Origin"] = "*"
        return response
    except Exception as e:
        logger.error(f"Ошибка при обновлении сегмента: {str(e)}", exc_info=True)
        response = JsonResponse(
            {"error": f"Ошибка при обновлении сегмента: {str(e)}"}, status=500
        )
        response["Access-Control-Allow-Origin"] = "*"
        return response


@login_required
@require_http_methods(["POST"])
def check_minutes_balance(request, transcript_id):
    """
    Проверяет, достаточно ли минут у пользователя для транскрибации файла
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Проверяем, что пользователь имеет право транскрибировать этот файл
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкционированного доступа к транскрипту {transcript_id}"
            )
            return JsonResponse(
                {"error": "У вас нет прав для этого действия"}, status=403
            )

        # Получаем количество секунд в файле и переводим в минуты
        audio_duration_minutes = transcript.audio_duration_seconds / 60
        required_minutes = int(audio_duration_minutes) + 1  # Округляем вверх

        # Проверяем баланс пользователя
        user = request.user
        minutes_left = user.minutes_left

        if minutes_left < required_minutes:
            # Недостаточно минут
            return JsonResponse(
                {
                    "success": False,
                    "minutes_left": minutes_left,
                    "required_minutes": required_minutes,
                    "error": "Недостаточно минут на счете",
                }
            )

        # Минут достаточно
        return JsonResponse(
            {
                "success": True,
                "minutes_left": minutes_left,
                "required_minutes": required_minutes,
            }
        )

    except Transcript.DoesNotExist:
        logger.warning(
            f"Транскрипт с ID {transcript_id} не найден при проверке баланса минут"
        )
        return JsonResponse(
            {"error": f"Транскрипт с ID {transcript_id} не найден"}, status=404
        )
    except Exception as e:
        logger.error(f"Ошибка при проверке баланса минут: {str(e)}", exc_info=True)
        return JsonResponse(
            {"error": "Произошла ошибка при проверке баланса минут"}, status=500
        )


@login_required
@require_http_methods(["POST"])
def deduct_minutes(request, transcript_id):
    """
    Списывает минуты у пользователя и запускает транскрипцию
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Проверяем, что пользователь имеет право изменять этот транскрипт
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкционированного доступа к транскрипту {transcript_id}"
            )

        # Проверяем, что транскрипт в правильном статусе
        if transcript.status != "waiting_for_transcription":
            return JsonResponse(
                {"error": f"Некорректный статус транскрипта: {transcript.status}"},
                status=400,
            )

        # Получаем количество секунд в файле и переводим в минуты
        audio_duration_minutes = transcript.audio_duration_seconds / 60
        required_minutes = int(audio_duration_minutes) + 1  # Округляем вверх

        # Проверяем баланс пользователя
        user = request.user
        minutes_left = user.minutes_left

        if minutes_left < required_minutes:
            # Недостаточно минут
            return JsonResponse(
                {"success": False, "error": "Недостаточно минут на счете"}, status=400
            )

        # Списываем минуты
        user.minutes_left -= required_minutes
        user.save()
        logger.info(f"Списано {required_minutes} минут у пользователя {user.email}")

        # Меняем статус транскрипта на "queued"
        transcript.status = "queued"
        transcript.save()
        logger.info(f"Статус транскрипта {transcript_id} изменен на 'queued'")

        return JsonResponse(
            {
                "success": True,
                "minutes_left": user.minutes_left,
                "deducted_minutes": required_minutes,
            }
        )

    except Transcript.DoesNotExist:
        logger.warning(f"Транскрипт с ID {transcript_id} не найден при списании минут")
        return JsonResponse(
            {"error": f"Транскрипт с ID {transcript_id} не найден"}, status=404
        )
    except Exception as e:
        logger.error(f"Ошибка при списании минут: {str(e)}", exc_info=True)
        return JsonResponse(
            {"error": "Произошла ошибка при списании минут"}, status=500
        )


@login_required
@require_http_methods(["POST"])
def refund_minutes(request, transcript_id):
    """
    Возвращает минуты пользователю при ошибке транскрипции
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Проверяем, что пользователь имеет право на возврат
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкционированного доступа к транскрипту {transcript_id}"
            )
            return JsonResponse(
                {"error": "У вас нет прав для этого действия"}, status=403
            )

        # Проверяем, что транскрипт завершился с ошибкой
        if transcript.status != "error":
            logger.warning(
                f"Попытка вернуть минуты для транскрипта {transcript_id}, который не в статусе ошибки"
            )
            return JsonResponse(
                {"error": "Транскрипт не находится в статусе ошибки"}, status=400
            )

        # Вычисляем, сколько минут нужно вернуть
        audio_duration_minutes = transcript.audio_duration_seconds / 60
        refund_minutes = int(audio_duration_minutes) + 1  # Округляем вверх

        # Возвращаем минуты
        user = request.user
        user.minutes_left += refund_minutes
        user.save()
        logger.info(f"Возвращено {refund_minutes} минут пользователю {user.email}")

        return JsonResponse(
            {
                "success": True,
                "minutes_left": user.minutes_left,
                "refunded_minutes": refund_minutes,
            }
        )

    except Transcript.DoesNotExist:
        logger.warning(f"Транскрипт с ID {transcript_id} не найден при возврате минут")
        return JsonResponse(
            {"error": f"Транскрипт с ID {transcript_id} не найден"}, status=404
        )
    except Exception as e:
        logger.error(f"Ошибка при возврате минут: {str(e)}", exc_info=True)
        return JsonResponse(
            {"error": "Произошла ошибка при возврате минут"}, status=500
        )


@login_required
def transcript_status_updates(request, transcript_id):
    """
    SSE для отслеживания изменений статуса транскрипта в реальном времени.
    """
    try:
        # Проверяем, существует ли такой транскрипт и принадлежит ли он текущему пользователю
        transcript = get_object_or_404(Transcript, id=transcript_id, user=request.user)
        logger.debug(f"Запрошено отслеживание статуса транскрипта: {transcript_id}")

        # Добавляем транскрипт в список активных, если его еще нет
        if str(transcript_id) not in active_transcripts:
            active_transcripts[str(transcript_id)] = {
                "status": transcript.status,
                "last_updated": timezone.now(),
            }
            logger.debug(
                f"Транскрипт {transcript_id} добавлен в список активных для отслеживания"
            )

        def event_stream():
            while True:
                try:
                    # Получаем актуальный статус из базы данных
                    current_transcript = Transcript.objects.get(id=transcript_id)
                    current_status = current_transcript.status

                    # Данные для отправки
                    data_to_send = {
                        "status": current_status,
                        "timestamp": timezone.now().isoformat(),
                    }

                    # Добавляем дополнительную информацию в зависимости от статуса
                    if current_status == "processing":
                        if (
                            hasattr(current_transcript, "processing_started_at")
                            and current_transcript.processing_started_at
                        ):
                            elapsed_seconds = (
                                timezone.now()
                                - current_transcript.processing_started_at
                            ).total_seconds()
                            data_to_send["elapsed_seconds"] = int(elapsed_seconds)

                    # Отправляем данные о статусе
                    logger.debug(
                        f"Отправка обновления статуса транскрипта {transcript_id}: {current_status}"
                    )
                    yield f"data: {json.dumps(data_to_send)}\n\n"

                    # Обновляем информацию в активных транскриптах
                    active_transcripts[str(transcript_id)] = {
                        "status": current_status,
                        "last_updated": timezone.now(),
                    }

                    # Если транскрипт завершил обработку или произошла ошибка, завершаем соединение
                    if current_status in ["completed", "error"]:
                        logger.debug(
                            f"Транскрипт {transcript_id} в статусе {current_status}, закрываем SSE соединение"
                        )
                        # Оставляем информацию в словаре на 30 секунд для возможных переподключений
                        timer = threading.Timer(
                            30, lambda: active_transcripts.pop(str(transcript_id), None)
                        )
                        timer.daemon = True
                        timer.start()
                        return

                    # Ждем перед повторной проверкой статуса
                    time.sleep(2)

                except Transcript.DoesNotExist:
                    logger.warning(
                        f"Транскрипт {transcript_id} не найден в базе данных"
                    )
                    yield f"data: {json.dumps({'status': 'error', 'message': 'Транскрипт не найден'})}\n\n"
                    # Удаляем транскрипт из активных
                    if str(transcript_id) in active_transcripts:
                        active_transcripts.pop(str(transcript_id), None)
                    return
                except Exception as e:
                    logger.error(
                        f"Ошибка при отслеживании статуса транскрипта {transcript_id}: {str(e)}"
                    )
                    yield f"data: {json.dumps({'status': 'error', 'message': str(e)})}\n\n"
                    return

        # Возвращаем SSE response
        response = StreamingHttpResponse(
            event_stream(), content_type="text/event-stream"
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response

    except Exception as e:
        logger.error(
            f"Ошибка при подключении к статусу транскрипта: {str(e)}", exc_info=True
        )
        return JsonResponse({"error": str(e)}, status=500)
