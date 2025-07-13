import json
import logging
import os
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from config.utils.admin_notifications import send_transcript_error_email

from .models import MinuteTransaction, Speaker, Transcript, TranscriptSegment
from .utils.audio import extract_audio_from_file
from .utils.export import export_to_docx
from .utils.storage import check_s3_connection, generate_s3_key

# Настройка логирования
logger = logging.getLogger(__name__)

# Словарь для хранения информации о загрузках
active_uploads = {}

# Словарь для хранения информации о временных файлах
temp_files = {}

# Thread pool для асинхронной обработки
executor = ThreadPoolExecutor(max_workers=4)


def get_audio_duration_from_file(file_path):
    """
    Определяет длительность аудио из файла по пути
    """
    try:
        import json
        import subprocess

        # Используем ffprobe для получения информации о файле
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            file_path,
        ]

        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode == 0:
            data = json.loads(result.stdout)
            duration = float(data["format"]["duration"])
            return duration
        else:
            logger.error(f"Ошибка ffprobe: {result.stderr}")
            return 0

    except Exception as e:
        logger.error(f"Ошибка при определении длительности файла {file_path}: {str(e)}")
        return 0


# Create your views here.


@login_required
def home(request):
    """
    Главная страница с последними транскриптами пользователя
    """
    # Получаем транскрипты пользователя, отсортированные по дате создания
    user_transcripts = Transcript.objects.filter(user=request.user).order_by(
        "-created_at"
    )

    # Добавляем пагинацию
    paginator = Paginator(user_transcripts, 20)  # 20 транскриптов на страницу
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(request, "index.html", {"page_obj": page_obj})


@login_required
def transcript_list(request):
    """
    Страница со списком всех транскриптов пользователя
    """
    # Получаем транскрипты пользователя, отсортированные по дате создания
    user_transcripts = Transcript.objects.filter(user=request.user).order_by(
        "-created_at"
    )

    # Добавляем пагинацию
    paginator = Paginator(
        user_transcripts, 12
    )  # 12 транскриптов на страницу для плитки
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(request, "transcript_list.html", {"page_obj": page_obj})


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

        # Обновляем статус для клиента (но без отправки через SSE)
        if upload_id in active_uploads:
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
        if upload_id in active_uploads:
            active_uploads[upload_id].update(
                {
                    "total_progress": 60,
                    "message": "Оптимизация аудио для распознавания...",
                }
            )

        # Убрали имитацию прогресса в реальном времени - больше не нужна

        try:
            # Определяем, нужно ли извлечение аудио
            is_video = content_type.startswith("video/")
            is_audio = content_type.startswith("audio/")

            if is_video or is_audio:
                # Извлекаем аудио из видео или оптимизируем аудио файл
                extracted_file_path = extract_audio_from_file(
                    temp_file_path, audio_file_path
                )
                logger.info(
                    f"Аудио обработано и сохранено в файл: {extracted_file_path}"
                )
            else:
                raise ValueError(f"Неподдерживаемый тип файла: {content_type}")

        except Exception as e:
            logger.error(f"Ошибка при обработке аудио: {str(e)}")
            raise

        # Обновляем прогресс после извлечения аудио
        if upload_id in active_uploads:
            active_uploads[upload_id].update(
                {
                    "total_progress": 70,
                    "message": "Подготавливаем к загрузке в хранилище...",
                }
            )

        # Загружаем в S3
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )

        # Функция для отслеживания прогресса загрузки в S3
        def upload_callback(bytes_transferred):
            if upload_id in active_uploads:
                # Получаем размер файла
                file_size = os.path.getsize(extracted_file_path)
                # Вычисляем процент загрузки (от 70% до 100%)
                upload_progress = (bytes_transferred / file_size) * 30  # 30% диапазон
                total_progress = 70 + upload_progress
                active_uploads[upload_id]["s3_progress"] = int(
                    (bytes_transferred / file_size) * 100
                )
                active_uploads[upload_id]["total_progress"] = int(total_progress)
                active_uploads[upload_id][
                    "message"
                ] = f"Загружаем в хранилище... {int((bytes_transferred / file_size) * 100)}%"

        logger.info(
            f"Начинаем загрузку файла {extracted_file_path} в S3 с ключом {s3_key}"
        )

        try:
            with open(extracted_file_path, "rb") as f:
                s3_client.upload_fileobj(
                    f,
                    settings.AWS_STORAGE_BUCKET_NAME,
                    s3_key,
                    Callback=upload_callback,
                )

            logger.info(f"Файл успешно загружен в S3: {s3_key}")
        except Exception as e:
            logger.error(f"Ошибка при загрузке файла в S3: {str(e)}")
            raise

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

        # Находим пользователя и возвращаем ему минуты
        from django.contrib.auth import get_user_model

        User = get_user_model()

        try:
            user = User.objects.get(email=user_email)

            # Проверяем, есть ли транзакция списания для этого транскрипта
            deduct_transaction = MinuteTransaction.objects.filter(
                transcript=transcript, status="deducted"
            ).first()

            if deduct_transaction:
                # Проверяем, не была ли уже сделана транзакция возврата
                refund_transaction = MinuteTransaction.objects.filter(
                    transcript=transcript, status="refunded"
                ).first()

                if not refund_transaction:
                    refund_minutes = deduct_transaction.amount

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
                        f"Автоматически возвращено {refund_minutes} минут пользователю {user_email} из-за ошибки транскрипции"
                    )
                else:
                    logger.info(
                        f"Минуты для транскрипта {transcript.id} уже были возвращены"
                    )
            else:
                logger.info(
                    f"Транзакция списания для транскрипта {transcript.id} не найдена, возврат не требуется"
                )

        except User.DoesNotExist:
            logger.error(
                f"Не удалось найти пользователя {user_email} для возврата минут"
            )
        except Exception as refund_error:
            logger.error(f"Ошибка при возврате минут: {str(refund_error)}")

    except NoCredentialsError:
        logger.error("AWS учетные данные не найдены")
        # Обновляем статус в базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()
            logger.info(f"Статус записи в БД {transcript_id} обновлен на 'error'")

            # Отправляем уведомление администратору
            send_transcript_error_email(transcript, "AWS учетные данные не найдены")
        except Exception as db_error:
            logger.error(f"Ошибка при обновлении статуса в БД: {str(db_error)}")

    except (BotoCoreError, ClientError) as e:
        logger.error(f"Ошибка при работе с AWS S3: {str(e)}")
        # Обновляем статус в базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()
            logger.info(f"Статус записи в БД {transcript_id} обновлен на 'error'")

            # Отправляем уведомление администратору
            send_transcript_error_email(
                transcript, f"Ошибка при работе с AWS S3: {str(e)}"
            )
        except Exception as db_error:
            logger.error(f"Ошибка при обновлении статуса в БД: {str(db_error)}")

    except Exception as e:
        logger.error(f"Ошибка при фоновой загрузке файла: {str(e)}", exc_info=True)

        # Обновляем статус в базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()
            logger.info(f"Статус записи в БД {transcript_id} обновлен на 'error'")

            # Отправляем уведомление администратору
            send_transcript_error_email(
                transcript, f"Ошибка при фоновой загрузке файла: {str(e)}"
            )

            # Находим пользователя и возвращаем ему минуты
            from django.contrib.auth import get_user_model

            User = get_user_model()

            try:
                user = User.objects.get(email=user_email)

                # Проверяем, есть ли транзакция списания для этого транскрипта
                deduct_transaction = MinuteTransaction.objects.filter(
                    transcript=transcript, status="deducted"
                ).first()

                if deduct_transaction:
                    # Проверяем, не была ли уже сделана транзакция возврата
                    refund_transaction = MinuteTransaction.objects.filter(
                        transcript=transcript, status="refunded"
                    ).first()

                    if not refund_transaction:
                        refund_minutes = deduct_transaction.amount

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
                            f"Автоматически возвращено {refund_minutes} минут пользователю {user_email} из-за ошибки транскрипции"
                        )
                    else:
                        logger.info(
                            f"Минуты для транскрипта {transcript.id} уже были возвращены"
                        )
                else:
                    logger.info(
                        f"Транзакция списания для транскрипта {transcript.id} не найдена, возврат не требуется"
                    )
            except User.DoesNotExist:
                logger.error(
                    f"Не удалось найти пользователя {user_email} для возврата минут"
                )
            except Exception as refund_error:
                logger.error(f"Ошибка при возврате минут: {str(refund_error)}")

        except Exception as db_error:
            logger.error(f"Ошибка при обновлении статуса в БД: {str(db_error)}")

        finally:
            # Удаляем информацию о загрузке
            if upload_id in active_uploads:
                del active_uploads[upload_id]


def process_file_async(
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
    Асинхронная обработка файла в отдельном потоке
    """
    try:
        logger.info(f"Начало асинхронной обработки файла {original_filename}")

        # Извлекаем аудио из видео или оптимизируем аудио
        audio_extension = ".mp3"
        audio_file_path = os.path.join(
            os.path.dirname(temp_file_path),
            f"{os.path.splitext(os.path.basename(temp_file_path))[0]}_audio{audio_extension}",
        )

        logger.debug(f"Извлечение аудио из файла: {temp_file_path} в {audio_file_path}")

        # Определяем, нужно ли извлечение аудио
        is_video = content_type.startswith("video/")
        is_audio = content_type.startswith("audio/")

        extracted_file_path = None
        if is_video or is_audio:
            # Извлекаем аудио из видео или оптимизируем аудио файл
            extracted_file_path = extract_audio_from_file(
                temp_file_path, audio_file_path
            )
            logger.info(f"Аудио обработано и сохранено в файл: {extracted_file_path}")
        else:
            raise ValueError(f"Неподдерживаемый тип файла: {content_type}")

        # Настраиваем S3 клиент
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )

        logger.info(
            f"Начинаем загрузку файла {extracted_file_path} в S3 с ключом {s3_key}"
        )

        # Загружаем файл в S3
        with open(extracted_file_path, "rb") as f:
            s3_client.upload_fileobj(
                f,
                settings.AWS_STORAGE_BUCKET_NAME,
                s3_key,
                ExtraArgs={"ContentType": "audio/mpeg"},
            )

        logger.info(f"Файл успешно загружен в S3: {s3_key}")

        # Обновляем статус в базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "waiting_for_transcription"
            transcript.save()
            logger.info(
                f"Статус записи в БД {transcript.id} обновлен на 'waiting_for_transcription'"
            )
        except Transcript.DoesNotExist:
            logger.error(f"Транскрипт с ID {transcript_id} не найден")

        # Очищаем временные файлы
        for temp_path in [temp_file_path, extracted_file_path]:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                    logger.debug(f"Временный файл {temp_path} удален")
                except Exception as cleanup_error:
                    logger.warning(
                        f"Ошибка при удалении временного файла {temp_path}: {str(cleanup_error)}"
                    )

        logger.info(
            f"Асинхронная обработка файла {original_filename} завершена успешно"
        )

    except Exception as e:
        logger.error(
            f"Ошибка при асинхронной обработке файла {original_filename}: {str(e)}",
            exc_info=True,
        )

        # Обновляем статус на ошибку
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()

            # Отправляем уведомление администратору
            send_transcript_error_email(
                transcript, f"Ошибка при асинхронной обработке: {str(e)}"
            )
        except Exception as db_error:
            logger.error(f"Ошибка при обновлении статуса транскрипта: {str(db_error)}")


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

        # БЫСТРАЯ ПРОВЕРКА ФАЙЛА
        logger.info(
            f"Получен файл: '{file.name}', размер: {file.size} байт, тип: {file.content_type}"
        )

        # Проверка на допустимый тип файла
        accepted_types = ["audio/", "video/"]
        if not any(file.content_type.startswith(t) for t in accepted_types):
            error_msg = f"Недопустимый тип файла: {file.content_type}. Поддерживаются только аудио и видео файлы."
            logger.warning(error_msg)
            return JsonResponse({"error": error_msg}, status=400)

        # Проверяем соединение с S3
        logger.debug("Проверка соединения с S3")
        s3_connected, s3_message = check_s3_connection()
        if not s3_connected:
            logger.error(f"Ошибка S3: {s3_message}")
            return JsonResponse(
                {"error": f"Ошибка подключения к хранилищу: {s3_message}"}, status=500
            )

        # Генерируем уникальный S3 ключ
        user_email = request.user.email
        file_id, s3_key = generate_s3_key(user_email, file.name)
        logger.info(f"Сгенерированный S3 ключ: {s3_key}")

        # Проверяем есть ли ID загрузки от клиента
        client_upload_id = request.POST.get("client_upload_id")
        upload_id = client_upload_id or str(uuid.uuid4())

        transcript = None
        temp_file_path = None

        try:
            # БЫСТРОЕ СОЗДАНИЕ ЗАПИСИ В БД
            transcript = Transcript.objects.create(
                id=file_id,
                user=request.user,
                name=file.name,
                s3_key=s3_key,
                file_size_bytes=file.size,
                audio_duration_seconds=0,  # Временно 0, обновим позже
                status="uploading",
            )
            logger.info(f"Создана запись в БД с ID: {transcript.id}")

            # Сохраняем файл во временное хранилище
            file_extension = os.path.splitext(file.name)[1]
            fd, temp_file_path = tempfile.mkstemp(suffix=file_extension)

            with os.fdopen(fd, "wb") as temp_file:
                file.seek(0)
                for chunk in file.chunks():
                    temp_file.write(chunk)

            logger.debug(f"Файл сохранен во временное хранилище: {temp_file_path}")

            # ВОЗВРАЩАЕМ БЫСТРЫЙ ОТВЕТ
            response_data = {
                "id": str(transcript.id),
                "name": transcript.name,
                "file_size_bytes": transcript.file_size_bytes,
                "audio_duration_seconds": 0,  # Временно 0
                "status": "uploading",
                "s3_key": transcript.s3_key,
                "upload_id": upload_id,
                "redirect_url": f"/transcripts/{transcript.id}/",
            }

            logger.info(f"Быстрый ответ отправлен для файла {file.name}")

            # ЗАПУСКАЕМ ОБРАБОТКУ В ФОНЕ
            import threading

            def process_in_background():
                try:
                    # Используем сохраненный временный файл вместо оригинального
                    logger.debug(f"Начало определения длительности файла: {file.name}")

                    # Определяем длительность аудио из временного файла
                    audio_duration = get_audio_duration_from_file(temp_file_path)

                    # Обновляем длительность в БД
                    transcript.audio_duration_seconds = int(audio_duration)
                    transcript.save()

                    # Извлекаем аудио
                    audio_extension = ".mp3"
                    audio_file_path = os.path.join(
                        os.path.dirname(temp_file_path),
                        f"{os.path.splitext(os.path.basename(temp_file_path))[0]}_audio{audio_extension}",
                    )

                    extracted_file_path = extract_audio_from_file(
                        temp_file_path, audio_file_path
                    )

                    # Загружаем в S3
                    s3_client = boto3.client(
                        "s3",
                        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                        endpoint_url=settings.AWS_S3_ENDPOINT_URL,
                        region_name=settings.AWS_S3_REGION_NAME,
                        use_ssl=settings.AWS_S3_USE_SSL,
                    )

                    with open(extracted_file_path, "rb") as f:
                        s3_client.upload_fileobj(
                            f,
                            settings.AWS_STORAGE_BUCKET_NAME,
                            s3_key,
                            ExtraArgs={"ContentType": "audio/mpeg"},
                        )

                    # Обновляем статус
                    transcript.status = "waiting_for_transcription"
                    transcript.save()

                    # Очищаем временные файлы
                    for temp_path in [temp_file_path, extracted_file_path]:
                        if temp_path and os.path.exists(temp_path):
                            try:
                                os.unlink(temp_path)
                            except:
                                pass

                    logger.info(f"Фоновая обработка файла {file.name} завершена")

                except Exception as e:
                    logger.error(f"Ошибка в фоновой обработке: {str(e)}")
                    transcript.status = "error"
                    transcript.save()
                    send_transcript_error_email(
                        transcript, f"Ошибка в фоновой обработке: {str(e)}"
                    )

            # Запускаем обработку в отдельном потоке
            thread = threading.Thread(target=process_in_background)
            thread.daemon = True
            thread.start()

            return JsonResponse(response_data)

        except Exception as e:
            error_message = f"Ошибка при обработке запроса: {str(e)}"
            logger.error(error_message, exc_info=True)

            if transcript:
                transcript.status = "error"
                transcript.save()
                send_transcript_error_email(transcript, error_message)

            return JsonResponse(
                {"error": error_message, "upload_id": upload_id}, status=500
            )

    # GET-запрос
    return render(request, "upload.html")


@login_required
def check_upload_status(request, transcript_id):
    """
    Проверка статуса загрузки файла
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id, user=request.user)

        response_data = {
            "id": str(transcript.id),
            "name": transcript.name,
            "file_size_bytes": transcript.file_size_bytes,
            "audio_duration_seconds": transcript.audio_duration_seconds,
            "status": transcript.status,
            "s3_key": transcript.s3_key,
        }

        return JsonResponse(response_data)

    except Transcript.DoesNotExist:
        return JsonResponse({"error": "Транскрипт не найден"}, status=404)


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
            allowed_statuses = [
                "waiting_for_transcription",
                "completed",
                "error",
            ]
            if transcript.status not in allowed_statuses:
                logger.warning(
                    f"Попытка удаления транскрипта {transcript_id} в запрещенном статусе '{transcript.status}'"
                )
                messages.error(
                    request,
                    "Невозможно удалить транскрипт в статусе обработки. Дождитесь завершения.",
                )
                return redirect("transcript_list")

            # Store the name for the confirmation message
            transcript_name = transcript.name

            # Delete the transcript (signals will handle S3 file deletion)
            transcript.delete()

            logger.info(
                f"Транскрипт {transcript_id} успешно удален пользователем {request.user}"
            )

            # Добавляем сообщение об успешном удалении
            messages.success(request, f'Транскрипт "{transcript_name}" успешно удален.')

            # Перенаправляем на страницу списка транскриптов
            return redirect("transcript_list")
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
                "uploading",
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

        # Проверяем, нет ли уже транзакции списания для этого транскрипта
        existing_transaction = MinuteTransaction.objects.filter(
            transcript=transcript, status="deducted"
        ).first()

        if existing_transaction:
            return JsonResponse(
                {"error": "Минуты для этого транскрипта уже были списаны"},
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

        # Создаем транзакцию списания
        MinuteTransaction.objects.create(
            user=user, transcript=transcript, amount=required_minutes, status="deducted"
        )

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

        # Проверяем, есть ли транзакция списания для этого транскрипта
        deduct_transaction = MinuteTransaction.objects.filter(
            transcript=transcript, status="deducted"
        ).first()

        if not deduct_transaction:
            logger.warning(
                f"Транзакция списания для транскрипта {transcript_id} не найдена"
            )
            return JsonResponse(
                {"error": "Транзакция списания для этого транскрипта не найдена"},
                status=400,
            )

        # Проверяем, не была ли уже сделана транзакция возврата
        refund_transaction = MinuteTransaction.objects.filter(
            transcript=transcript, status="refunded"
        ).first()

        if refund_transaction:
            logger.warning(
                f"Попытка повторного возврата минут для транскрипта {transcript_id}"
            )
            return JsonResponse(
                {"error": "Минуты для этого транскрипта уже были возвращены"},
                status=400,
            )

        # Вычисляем, сколько минут нужно вернуть
        refund_minutes = deduct_transaction.amount

        # Возвращаем минуты
        user = request.user
        user.minutes_left += refund_minutes
        user.save()

        # Создаем транзакцию возврата
        MinuteTransaction.objects.create(
            user=user, transcript=transcript, amount=refund_minutes, status="refunded"
        )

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
