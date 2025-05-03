import json
import logging
import os
import tempfile
import threading
import time
import uuid

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import render

from .models import Transcript
from .utils.audio import get_audio_duration
from .utils.storage import check_s3_connection, generate_s3_key, upload_file_to_s3

# Настройка логирования
logger = logging.getLogger(__name__)

# Хранилище активных загрузок для отслеживания прогресса
# Ключ: upload_id, Значение: dict с данными о прогрессе
active_uploads = {}

# Хранилище временных файлов
# Ключ: upload_id, Значение: путь к временному файлу
temp_files = {}

# Create your views here.


def home(request):
    """
    Домашняя страница сервиса
    """
    logger.debug("Запрос домашней страницы")
    return render(request, "index.html")


@login_required
def upload_progress(request, upload_id):
    """
    Endpoint для отправки обновлений о прогрессе загрузки через SSE
    """
    logger.debug(f"Начало отслеживания прогресса для загрузки {upload_id}")

    # Проверяем существует ли запись о загрузке
    if upload_id not in active_uploads:
        logger.warning(f"Запрос на отслеживание несуществующей загрузки: {upload_id}")
        active_uploads[upload_id] = {
            "s3_progress": 0,
            "total_progress": 80,  # Показываем 80% как начальное значение
            "message": "Подготовка к загрузке...",
        }

    def event_stream():
        last_progress = -1
        wait_time = 0
        max_wait_time = 120  # Увеличиваем максимальное время ожидания до 2 минут

        # Отправляем начальное сообщение для установки соединения
        initial_data = {
            "upload_id": upload_id,
            "progress": active_uploads.get(upload_id, {}).get("total_progress", 80),
            "s3_progress": active_uploads.get(upload_id, {}).get("s3_progress", 0),
            "status": "uploading",
            "message": active_uploads.get(upload_id, {}).get(
                "message", "Подготовка к загрузке..."
            ),
        }
        yield f"data: {json.dumps(initial_data)}\n\n"

        while wait_time < max_wait_time:
            # Если загрузка завершена или отменена, отправляем последнее обновление и завершаем
            if upload_id in active_uploads and active_uploads[upload_id].get(
                "completed", False
            ):
                data = {
                    "upload_id": upload_id,
                    "progress": 100,
                    "s3_progress": 100,
                    "status": "completed",
                    "message": "Загрузка завершена",
                }
                yield f"data: {json.dumps(data)}\n\n"
                logger.debug(f"Отправлено завершающее событие для загрузки {upload_id}")

                # Задержка перед удалением информации о загрузке
                time.sleep(2)

                # Удаляем информацию о завершенной загрузке
                if upload_id in active_uploads:
                    del active_uploads[upload_id]
                    logger.debug(
                        f"Удалена информация о завершенной загрузке {upload_id}"
                    )
                break

            # Если загрузка еще активна, отправляем обновление о прогрессе
            if upload_id in active_uploads:
                progress_data = active_uploads[upload_id]
                current_progress = progress_data.get("total_progress", 80)
                current_s3_progress = progress_data.get("s3_progress", 0)

                # Отправляем обновление только если прогресс изменился или каждые 3 секунды
                if current_progress != last_progress or wait_time % 3 == 0:
                    data = {
                        "upload_id": upload_id,
                        "progress": current_progress,
                        "s3_progress": current_s3_progress,
                        "status": "uploading",
                        "message": progress_data.get(
                            "message", "Загрузка файла в хранилище..."
                        ),
                    }
                    yield f"data: {json.dumps(data)}\n\n"
                    logger.debug(
                        f"Отправлено обновление прогресса для {upload_id}: {current_progress}% (S3: {current_s3_progress}%)"
                    )
                    last_progress = current_progress

            # Пауза между проверками статуса
            time.sleep(0.5)
            wait_time += 0.5

        # Если время ожидания истекло, отправляем сообщение об ошибке
        if wait_time >= max_wait_time:
            data = {
                "upload_id": upload_id,
                "progress": 0,
                "s3_progress": 0,
                "status": "error",
                "message": "Время ожидания истекло",
            }
            yield f"data: {json.dumps(data)}\n\n"
            logger.warning(f"Истекло время ожидания для загрузки {upload_id}")

            # Удаляем информацию о загрузке
            if upload_id in active_uploads:
                del active_uploads[upload_id]
                logger.debug(
                    f"Удалена информация о загрузке с истекшим временем {upload_id}"
                )

    response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"  # Отключаем буферизацию для Nginx
    return response


def update_upload_progress(upload_id, s3_progress, total_progress, message=None):
    """
    Обновляет информацию о прогрессе загрузки
    """
    if upload_id not in active_uploads:
        active_uploads[upload_id] = {}

    active_uploads[upload_id].update(
        {
            "s3_progress": s3_progress,
            "total_progress": total_progress,
            "message": message or f"Загрузка в хранилище: {s3_progress}%",
        }
    )
    logger.debug(
        f"Прогресс загрузки {upload_id}: S3={s3_progress}%, Общий={total_progress}%"
    )


def mark_upload_completed(upload_id):
    """
    Отмечает загрузку как завершенную
    """
    if upload_id in active_uploads:
        active_uploads[upload_id]["completed"] = True
        active_uploads[upload_id]["s3_progress"] = 100
        active_uploads[upload_id]["total_progress"] = 100
        active_uploads[upload_id]["message"] = "Загрузка завершена"
        logger.debug(f"Загрузка {upload_id} отмечена как завершенная")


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
    Фоновая обработка загрузки файла в S3
    """
    try:
        logger.debug(f"Начало фоновой загрузки файла в S3 с ID: {upload_id}")

        # Открываем временный файл для загрузки в S3
        with open(temp_file_path, "rb") as file_obj:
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

            # Оборачиваем файловый объект
            wrapped_file = FileWrapper(
                file_obj, original_filename, content_type, file_size
            )

            # Загружаем файл в S3
            upload_file_to_s3(
                wrapped_file,
                s3_key,
                on_progress=update_upload_progress,
                upload_id=upload_id,
            )

        logger.info(f"Файл успешно загружен в S3 с ID: {upload_id}")

        # Очищаем временный файл
        try:
            if os.path.exists(temp_file_path):
                os.unlink(temp_file_path)
                logger.debug(f"Временный файл {temp_file_path} удален")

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

        logger.info(f"Фоновая загрузка для пользователя {user_email} завершена успешно")
    except Exception as e:
        logger.error(f"Ошибка при фоновой загрузке файла: {str(e)}", exc_info=True)

        # Очищаем временный файл в случае ошибки
        try:
            if os.path.exists(temp_file_path):
                os.unlink(temp_file_path)
                logger.debug(f"Временный файл {temp_file_path} удален после ошибки")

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
            "total_progress": 80,  # Начинаем с 80%, т.к. файл уже загружен на сервер
            "message": "Определение длительности файла...",
        }

        transcript = None
        temp_file_path = None

        try:
            # Определяем длительность файла
            logger.debug("Определение длительности файла")
            try:
                audio_duration_seconds = get_audio_duration(file)
                logger.info(
                    f"Определена длительность файла: {audio_duration_seconds} сек"
                )
            except Exception as e:
                logger.warning(
                    f"Не удалось точно определить длительность файла. Ошибка: {str(e)}"
                )
                # Используем приблизительную оценку на основе размера файла
                audio_duration_seconds = max(
                    60, min(file.size / (1024 * 1024) * 60, 10800)
                )
                logger.info(
                    f"Используем приблизительную длительность: {audio_duration_seconds} сек"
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
                audio_duration_seconds=int(audio_duration_seconds),
            )
            logger.info(f"Создана запись в БД с ID: {transcript.id}")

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
