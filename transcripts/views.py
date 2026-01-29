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

# Configure logging
logger = logging.getLogger(__name__)

# Dictionary for storing upload information
active_uploads = {}

# Dictionary for storing temporary file information
temp_files = {}

# Thread pool for asynchronous processing
executor = ThreadPoolExecutor(max_workers=4)


def get_audio_duration_from_file(file_path):
    """
    Determine audio duration from file path.
    """
    try:
        import json
        import subprocess

        # Use ffprobe to get file information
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
            logger.error(f"ffprobe error: {result.stderr}")
            return 0

    except Exception as e:
        logger.error(f"Error determining file duration {file_path}: {str(e)}")
        return 0


# Create your views here.


@login_required
def home(request):
    """
    Home page with user's recent transcripts.
    """
    # Get user's transcripts sorted by creation date
    user_transcripts = Transcript.objects.filter(user=request.user).order_by(
        "-created_at"
    )

    # Add pagination
    paginator = Paginator(user_transcripts, 20)  # 20 transcripts per page
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(request, "index.html", {"page_obj": page_obj})


@login_required
def transcript_list(request):
    """
    Page with list of all user transcripts.
    """
    # Get user's transcripts sorted by creation date
    user_transcripts = Transcript.objects.filter(user=request.user).order_by(
        "-created_at"
    )

    # Add pagination
    paginator = Paginator(
        user_transcripts, 12
    )  # 12 transcripts per page for tiles
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(request, "transcript_list.html", {"page_obj": page_obj})


def update_upload_progress(upload_id, s3_progress, total_progress, message=None):
    """
    Update upload progress information.
    """
    if upload_id not in active_uploads:
        active_uploads[upload_id] = {}

    # Scale S3 progress from 80% to 100%
    scaled_progress = 80 + (s3_progress * 0.2)  # from 80% to 100%

    active_uploads[upload_id].update(
        {
            "s3_progress": s3_progress,
            "total_progress": scaled_progress,
            "message": message or f"Загрузка  to  хранилище: {s3_progress}%",
        }
    )
    logger.debug(
        f"Прогресс загрузки {upload_id}: S3={s3_progress}%, Общий={scaled_progress:.1f}%"
    )


def mark_upload_completed(upload_id):
    """
    Mark upload as completed.
    """
    if upload_id in active_uploads:
        active_uploads[upload_id]["completed"] = True
        active_uploads[upload_id]["s3_progress"] = 100
        active_uploads[upload_id]["total_progress"] = 100
        active_uploads[upload_id]["message"] = "File uploaded, awaiting transcription"
        active_uploads[upload_id]["status"] = "waiting_for_transcription"
        logger.debug(
            f"Загрузка {upload_id} отмечена как за to ершенная, статус: waiting_for_transcription"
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
    Function to process file in background.
    """
    try:
        logger.debug(f"Starting background file upload to S3 with ID: {upload_id}")

        # Update status for client (but without sending via SSE)
        if upload_id in active_uploads:
            active_uploads[upload_id].update(
                {
                    "s3_progress": 0,
                    "total_progress": 50,
                    "message": "Extracting audio...",
                }
            )

        # Extract audio from video or optimize audio
        audio_extension = ".mp3"  # По умолчанию используем формат mp3
        audio_file_path = os.path.join(
            os.path.dirname(temp_file_path),
            f"{os.path.splitext(os.path.basename(temp_file_path))[0]}_audio{audio_extension}",
        )

        logger.debug(f"Extracting audio from file: {temp_file_path}  to  {audio_file_path}")

        # Обно to ляем прогресс до 60%
        if upload_id in active_uploads:
            active_uploads[upload_id].update(
                {
                    "total_progress": 60,
                    "message": "Optimizing audio for recognition...",
                }
            )

        # Убрали имитацию прогресса  to  реальном  to ремени - больше не нужна

        try:
            # Determine if audio extraction is needed
            is_video = content_type.startswith("video/")
            is_audio = content_type.startswith("audio/")

            if is_video or is_audio:
                # Extract audio from video or optimize audio файл
                extracted_file_path = extract_audio_from_file(
                    temp_file_path, audio_file_path
                )
                logger.info(
                    f"Audio processed and saved to file: {extracted_file_path}"
                )
            else:
                raise ValueError(f"Неподдержи to аемый тип файла: {content_type}")

        except Exception as e:
            logger.error(f"Error processing audio: {str(e)}")
            raise

        # Обно to ляем прогресс после из to лечения аудио
        if upload_id in active_uploads:
            active_uploads[upload_id].update(
                {
                    "total_progress": 70,
                    "message": "Подгота to ли to аем к загрузке  to  хранилище...",
                }
            )

        # Загружаем  to  S3
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )

        # Функция для отслежи to ания прогресса загрузки  to  S3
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
                ] = f"Загружаем  to  хранилище... {int((bytes_transferred / file_size) * 100)}%"

        logger.info(
            f"Начинаем загрузку файла {extracted_file_path}  to  S3 с ключом {s3_key}"
        )

        try:
            with open(extracted_file_path, "rb") as f:
                s3_client.upload_fileobj(
                    f,
                    settings.AWS_STORAGE_BUCKET_NAME,
                    s3_key,
                    Callback=upload_callback,
                )

            logger.info(f"File successfully uploaded to S3: {s3_key}")
        except Exception as e:
            logger.error(f"Error uploading file to S3: {str(e)}")
            raise

        # Очищаем  to ременные файлы
        try:
            if os.path.exists(temp_file_path):
                os.unlink(temp_file_path)
                logger.debug(f"Temporary file {temp_file_path} deleted")

            if os.path.exists(extracted_file_path):
                os.unlink(extracted_file_path)
                logger.debug(f"Extracted audio file {extracted_file_path} deleted")

            # Удаляем запись о  to ременном файле
            if upload_id in temp_files:
                del temp_files[upload_id]
        except Exception as e:
            logger.warning(f"Ошибка при deletedии  to ременного файла: {str(e)}")

        # Отмечаем загрузку как за to ершенную
        mark_upload_completed(upload_id)

        # Обно to ляем статус  to  базе данных
        transcript = Transcript.objects.get(id=transcript_id)
        if transcript.status == "error":
            logger.warning(
                f"Transcript {transcript_id} marked as error but S3 upload successful"
            )
        # Устана to ли to аем статус "waiting_for_transcription" после успешной загрузки
        transcript.status = "waiting_for_transcription"
        transcript.save()
        logger.info(
            f"Database record status {transcript_id} updated to 'waiting_for_transcription'"
        )

        logger.info(f"Background upload for user {user_email} completed successfully")

        # Находим пользо to ателя и  to оз to ращаем ему минуты
        from django.contrib.auth import get_user_model

        User = get_user_model()

        try:
            user = User.objects.get(email=user_email)

            # Про to еряем, есть ли транзакция списания для этого транскрипта
            deduct_transaction = MinuteTransaction.objects.filter(
                transcript=transcript, status="deducted"
            ).first()

            if deduct_transaction:
                # Про to еряем, не была ли уже сделана транзакция  to оз to рата
                refund_transaction = MinuteTransaction.objects.filter(
                    transcript=transcript, status="refunded"
                ).first()

                if not refund_transaction:
                    refund_minutes = deduct_transaction.amount

                    user.minutes_left += refund_minutes
                    user.save()

                    # Создаем транзакцию  to оз to рата
                    MinuteTransaction.objects.create(
                        user=user,
                        transcript=transcript,
                        amount=refund_minutes,
                        status="refunded",
                    )

                    logger.info(
                        f"А to томатически  to оз to ращено {refund_minutes} минут пользо to ателю {user_email} из-за ошибки транскрипции"
                    )
                else:
                    logger.info(
                        f"Минуты для транскрипта {transcript.id} уже были  to оз to ращены"
                    )
            else:
                logger.info(
                    f"Транзакция списания для транскрипта {transcript.id} not foundа,  to оз to рат не требуется"
                )

        except User.DoesNotExist:
            logger.error(
                f"Не удалось найти пользо to ателя {user_email} для  to оз to рата минут"
            )
        except Exception as refund_error:
            logger.error(f"Error refunding minutes: {str(refund_error)}")

    except NoCredentialsError:
        logger.error("AWS credentials not found")
        # Обно to ляем статус  to  базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()
            logger.info(f"Database record status {transcript_id} updated to 'error'")

            # Отпра to ляем у to едомление администратору
            send_transcript_error_email(transcript, "AWS credentials not found")
        except Exception as db_error:
            logger.error(f"Error updating status in database: {str(db_error)}")

    except (BotoCoreError, ClientError) as e:
        logger.error(f"Error working with AWS S3: {str(e)}")
        # Обно to ляем статус  to  базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()
            logger.info(f"Database record status {transcript_id} updated to 'error'")

            # Отпра to ляем у to едомление администратору
            send_transcript_error_email(
                transcript, f"Error working with AWS S3: {str(e)}"
            )
        except Exception as db_error:
            logger.error(f"Error updating status in database: {str(db_error)}")

    except Exception as e:
        logger.error(f"Error during background file upload: {str(e)}", exc_info=True)

        # Обно to ляем статус  to  базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()
            logger.info(f"Database record status {transcript_id} updated to 'error'")

            # Отпра to ляем у to едомление администратору
            send_transcript_error_email(
                transcript, f"Error during background file upload: {str(e)}"
            )

            # Находим пользо to ателя и  to оз to ращаем ему минуты
            from django.contrib.auth import get_user_model

            User = get_user_model()

            try:
                user = User.objects.get(email=user_email)

                # Про to еряем, есть ли транзакция списания для этого транскрипта
                deduct_transaction = MinuteTransaction.objects.filter(
                    transcript=transcript, status="deducted"
                ).first()

                if deduct_transaction:
                    # Про to еряем, не была ли уже сделана транзакция  to оз to рата
                    refund_transaction = MinuteTransaction.objects.filter(
                        transcript=transcript, status="refunded"
                    ).first()

                    if not refund_transaction:
                        refund_minutes = deduct_transaction.amount

                        user.minutes_left += refund_minutes
                        user.save()

                        # Создаем транзакцию  to оз to рата
                        MinuteTransaction.objects.create(
                            user=user,
                            transcript=transcript,
                            amount=refund_minutes,
                            status="refunded",
                        )

                        logger.info(
                            f"А to томатически  to оз to ращено {refund_minutes} минут пользо to ателю {user_email} из-за ошибки транскрипции"
                        )
                    else:
                        logger.info(
                            f"Минуты для транскрипта {transcript.id} уже были  to оз to ращены"
                        )
                else:
                    logger.info(
                        f"Транзакция списания для транскрипта {transcript.id} not foundа,  to оз to рат не требуется"
                    )
            except User.DoesNotExist:
                logger.error(
                    f"Не удалось найти пользо to ателя {user_email} для  to оз to рата минут"
                )
            except Exception as refund_error:
                logger.error(f"Error refunding minutes: {str(refund_error)}")

        except Exception as db_error:
            logger.error(f"Error updating status in database: {str(db_error)}")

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
    Асинхронная обработка файла  to  отдельном потоке
    """
    try:
        logger.info(f"Starting asynchronous file processing {original_filename}")

        # Extract audio from video or optimize audio
        audio_extension = ".mp3"
        audio_file_path = os.path.join(
            os.path.dirname(temp_file_path),
            f"{os.path.splitext(os.path.basename(temp_file_path))[0]}_audio{audio_extension}",
        )

        logger.debug(f"Extracting audio from file: {temp_file_path}  to  {audio_file_path}")

        # Determine if audio extraction is needed
        is_video = content_type.startswith("video/")
        is_audio = content_type.startswith("audio/")

        extracted_file_path = None
        if is_video or is_audio:
            # Extract audio from video or optimize audio файл
            extracted_file_path = extract_audio_from_file(
                temp_file_path, audio_file_path
            )
            logger.info(f"Audio processed and saved to file: {extracted_file_path}")
        else:
            raise ValueError(f"Неподдержи to аемый тип файла: {content_type}")

        # Настраи to аем S3 клиент
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            region_name=settings.AWS_S3_REGION_NAME,
            use_ssl=settings.AWS_S3_USE_SSL,
        )

        logger.info(
            f"Начинаем загрузку файла {extracted_file_path}  to  S3 с ключом {s3_key}"
        )

        # Загружаем файл  to  S3
        with open(extracted_file_path, "rb") as f:
            s3_client.upload_fileobj(
                f,
                settings.AWS_STORAGE_BUCKET_NAME,
                s3_key,
                ExtraArgs={"ContentType": "audio/mpeg"},
            )

        logger.info(f"File successfully uploaded to S3: {s3_key}")

        # Обно to ляем статус  to  базе данных
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "waiting_for_transcription"
            transcript.save()
            logger.info(
                f"Database record status {transcript.id} updated to 'waiting_for_transcription'"
            )
        except Transcript.DoesNotExist:
            logger.error(f"Transcript с ID {transcript_id} not found")

        # Очищаем  to ременные файлы
        for temp_path in [temp_file_path, extracted_file_path]:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                    logger.debug(f"Temporary file {temp_path} deleted")
                except Exception as cleanup_error:
                    logger.warning(
                        f"Ошибка при deletedии  to ременного файла {temp_path}: {str(cleanup_error)}"
                    )

        logger.info(
            f"Асинхронная обработка файла {original_filename} completed successfully"
        )

    except Exception as e:
        logger.error(
            f"Error during asynchronous processing файла {original_filename}: {str(e)}",
            exc_info=True,
        )

        # Обно to ляем статус на ошибку
        try:
            transcript = Transcript.objects.get(id=transcript_id)
            transcript.status = "error"
            transcript.save()

            # Отпра to ляем у to едомление администратору
            send_transcript_error_email(
                transcript, f"Error during asynchronous processing: {str(e)}"
            )
        except Exception as db_error:
            logger.error(f"Error updating transcript status: {str(db_error)}")


@login_required
def upload_file(request):
    """
    Страница для загрузки аудио/ to идео файло to .
    """
    logger.debug(
        f"Запрос страницы загрузки файло to  от пользо to ателя {request.user.email}"
    )

    if request.method == "POST":
        logger.info(
            f"Начало обработки POST-запроса от пользо to ателя {request.user.email}"
        )

        file = request.FILES.get("file")
        if not file:
            logger.warning("Request without file")
            return JsonResponse({"error": "Файл not found"}, status=400)

        # БЫСТРАЯ ПРОВЕРКА ФАЙЛА
        logger.info(
            f"Получен файл: '{file.name}', размер: {file.size} байт, тип: {file.content_type}"
        )

        # Про to ерка на допустимый тип файла
        accepted_types = ["audio/", "video/"]
        if not any(file.content_type.startswith(t) for t in accepted_types):
            error_msg = f"Недопустимый тип файла: {file.content_type}. Поддержи to аются только аудио и  to идео файлы."
            logger.warning(error_msg)
            return JsonResponse({"error": error_msg}, status=400)

        # Про to еряем соединение с S3
        logger.debug("Checking S3 connection")
        s3_connected, s3_message = check_s3_connection()
        if not s3_connected:
            logger.error(f"S3 error: {s3_message}")
            return JsonResponse(
                {"error": f"Ошибка подключения к хранилищу: {s3_message}"}, status=500
            )

        # Генерируем уникальный S3 ключ
        user_email = request.user.email
        file_id, s3_key = generate_s3_key(user_email, file.name)
        logger.info(f"Generated S3 key: {s3_key}")

        # Про to еряем есть ли ID загрузки от клиента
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
                audio_duration_seconds=0,  # Временно 0, обно to им позже
                status="uploading",
            )
            logger.info(f"Создана запись  to  БД с ID: {transcript.id}")

            # Сохраняем файл  to о  to ременное хранилище
            file_extension = os.path.splitext(file.name)[1]
            fd, temp_file_path = tempfile.mkstemp(suffix=file_extension)

            with os.fdopen(fd, "wb") as temp_file:
                file.seek(0)
                for chunk in file.chunks():
                    temp_file.write(chunk)

            logger.debug(f"Файл сохранен  to о  to ременное хранилище: {temp_file_path}")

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

            logger.info(f"Быстрый от to ет отпра to лен для файла {file.name}")

            # ЗАПУСКАЕМ ОБРАБОТКУ В ФОНЕ
            import threading

            def process_in_background():
                try:
                    # Используем сохраненный  to ременный файл  to место оригинального
                    logger.debug(f"Начало определения длительности файла: {file.name}")

                    # Определяем длительность аудио из  to ременного файла
                    audio_duration = get_audio_duration_from_file(temp_file_path)

                    # Обно to ляем длительность  to  БД
                    transcript.audio_duration_seconds = int(audio_duration)
                    transcript.save()

                    # Из to лекаем аудио
                    audio_extension = ".mp3"
                    audio_file_path = os.path.join(
                        os.path.dirname(temp_file_path),
                        f"{os.path.splitext(os.path.basename(temp_file_path))[0]}_audio{audio_extension}",
                    )

                    extracted_file_path = extract_audio_from_file(
                        temp_file_path, audio_file_path
                    )

                    # Загружаем  to  S3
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

                    # Обно to ляем статус
                    transcript.status = "waiting_for_transcription"
                    transcript.save()

                    # Очищаем  to ременные файлы
                    for temp_path in [temp_file_path, extracted_file_path]:
                        if temp_path and os.path.exists(temp_path):
                            try:
                                os.unlink(temp_path)
                            except:
                                pass

                    logger.info(f"Фоно to ая обработка файла {file.name} за to ершена")

                except Exception as e:
                    logger.error(f"Ошибка  to  фоно to ой обработке: {str(e)}")
                    transcript.status = "error"
                    transcript.save()
                    send_transcript_error_email(
                        transcript, f"Ошибка  to  фоно to ой обработке: {str(e)}"
                    )

            # Запускаем обработку  to  отдельном потоке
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
    Про to ерка статуса загрузки файла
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
        return JsonResponse({"error": "Transcript not found"}, status=404)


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

        # Формируем полную ссылку для скачи to ания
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

        # Если статус транскрипта "За to ершено", доба to ляем информацию о спикерах и транскрипте
        if transcript.status == "completed":
            # Получаем  to сех спикеро to  для данного транскрипта
            speakers = transcript.speakers.all()

            # Изменяем структуру данных для более простого доступа  to  шаблоне
            speaker_data = []

            # Создаем плоский список  to сех сегменто to  для но to ого интерфейса
            all_segments = []

            # Для каждого спикера получаем его сегменты и сортируем их по  to ремени начала
            for speaker in speakers:
                segments = speaker.segments.all().order_by("start_seconds")

                # Форматируем  to ремя начала и окончания для каждого сегмента
                formatted_segments = []
                for segment in segments:
                    # Форматируем  to ремя начала
                    start_minutes = int(segment.start_seconds // 60)
                    start_seconds = int(segment.start_seconds % 60)
                    start_time = f"{start_minutes:02d}:{start_seconds:02d}"

                    # Форматируем  to ремя окончания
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

            # Сортируем  to се сегменты по  to ремени начала
            all_segments.sort(key=lambda x: x["start_seconds"])

            # Доба to ляем информацию о спикерах и сегментах  to  контекст
            context["speakers"] = speakers
            context["speaker_data"] = speaker_data
            context["segments"] = all_segments

        return render(request, "transcript_detail.html", context)
    except Transcript.DoesNotExist:
        logger.warning(f"Transcript с ID {transcript_id} not found")
        raise Http404(f"Transcript с ID {transcript_id} not found")
    except Exception as e:
        logger.error(f"Ошибка при получении транскрипта: {str(e)}", exc_info=True)
        # Для 500 ошибки нужно просто пробросить исключение  to ыше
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
                    f"Попытка deletedия транскрипта {transcript_id}  to  запрещенном статусе '{transcript.status}'"
                )
                messages.error(
                    request,
                    "Не to озможно удалить транскрипт  to  статусе обработки. Дождитесь за to ершения.",
                )
                return redirect("transcript_list")

            # Store the name for the confirmation message
            transcript_name = transcript.name

            # Delete the transcript (signals will handle S3 file deletion)
            transcript.delete()

            logger.info(
                f"Transcript {transcript_id} успешно deleted пользо to ателем {request.user}"
            )

            # Доба to ляем сообщение об успешном deletedии
            messages.success(request, f'Transcript "{transcript_name}" успешно deleted.')

            # Перенапра to ляем на страницу списка транскрипто to 
            return redirect("transcript_list")
        else:
            logger.warning(
                f"Попытка несанкциониро to анного deletedия транскрипта {transcript_id}"
            )
            raise PermissionDenied("У  to ас нет пра to  для deletedия этого транскрипта")

    except Transcript.DoesNotExist:
        logger.warning(
            f"Transcript с ID {transcript_id} not found при попытке deletedия"
        )
        raise Http404(f"Transcript с ID {transcript_id} not found")
    except Exception as e:
        if isinstance(e, PermissionDenied):
            raise
        logger.error(f"Ошибка при deletedии транскрипта: {str(e)}", exc_info=True)
        raise


def handler404(request, exception):
    """
    Обработчик ошибки 404 (страница not foundа)
    """
    return render(request, "404.html", status=404)


def handler500(request):
    """
    Обработчик ошибки 500 ( to нутренняя ошибка сер to ера)
    """
    return render(request, "500.html", status=500)


@login_required
@require_http_methods(["PATCH", "OPTIONS"])
def update_transcript(request, transcript_id):
    """
    Обно to ление данных транскрипта
    """
    # Обработка OPTIONS запроса для пред to арительной про to ерки CORS
    if request.method == "OPTIONS":
        response = JsonResponse({"status": "ok"})
        response["Allow"] = "PATCH, OPTIONS"
        return response

    try:
        # Получаем данные из тела запроса
        data = json.loads(request.body)

        # Получаем транскрипт
        transcript = Transcript.objects.get(id=transcript_id)

        # Про to еряем, что пользо to атель имеет пра to о изменять этот транскрипт
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкциониро to анного изменения транскрипта {transcript_id}"
            )
            return JsonResponse(
                {"error": "У  to ас нет пра to  для изменения этого транскрипта"}, status=403
            )

        # Обно to ляем имя, если оно предоста to лено
        if "name" in data:
            transcript.name = data["name"]
            logger.info(f"Имя транскрипта {transcript_id} изменено на '{data['name']}'")

        # Обно to ляем статус, если он предоста to лен и  to алиден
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
                    f"Попытка устано to ить недопустимый статус '{data['status']}' для транскрипта {transcript_id}"
                )
                return JsonResponse(
                    {"error": f"Недопустимый статус: {data['status']}"}, status=400
                )

        # Сохраняем изменения
        transcript.save()

        # Воз to ращаем обно to ленные данные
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
            f"Transcript с ID {transcript_id} not found при попытке обно to ления"
        )
        return JsonResponse(
            {"error": f"Transcript с ID {transcript_id} not found"}, status=404
        )
    except json.JSONDecodeError:
        logger.warning(
            f"Не to ерный формат JSON  to  запросе на обно to ление транскрипта {transcript_id}"
        )
        return JsonResponse({"error": "Не to ерный формат данных"}, status=400)
    except Exception as e:
        logger.error(f"Ошибка при обно to лении транскрипта: {str(e)}", exc_info=True)
        return JsonResponse(
            {"error": f"Ошибка при обно to лении транскрипта: {str(e)}"}, status=500
        )


def export_transcript_docx(request, transcript_id):
    """
    Экспортирует транскрипт  to  формат .docx и  to оз to ращает его для скачи to ания
    """
    try:
        # Получаем транскрипт
        transcript = Transcript.objects.get(id=transcript_id)

        # Про to еряем, за to ершена ли обработка транскрипта
        if transcript.status != "completed":
            logger.warning(
                f"Попытка экспорта неза to ершенного транскрипта {transcript_id}"
            )
            return JsonResponse(
                {"error": "Нельзя экспортиро to ать неза to ершенный транскрипт"}, status=400
            )

        # Генерируем документ и  to оз to ращаем его для скачи to ания
        logger.info(f"Экспорт транскрипта {transcript_id}  to  формат .docx")
        return export_to_docx(transcript_id)

    except Transcript.DoesNotExist:
        logger.warning(
            f"Transcript с ID {transcript_id} not found при попытке экспорта"
        )
        raise Http404(f"Transcript с ID {transcript_id} not found")
    except Exception as e:
        logger.error(f"Ошибка при экспорте транскрипта: {str(e)}", exc_info=True)
        return JsonResponse({"error": "Произошла ошибка при экспорте"}, status=500)


@require_http_methods(["PATCH", "OPTIONS"])
def update_speaker(request, speaker_id):
    """
    Обно to ление имени спикера
    """
    # Обработка OPTIONS запроса для пред to арительной про to ерки CORS
    if request.method == "OPTIONS":
        response = JsonResponse({"status": "ok"})
        response["Allow"] = "PATCH, OPTIONS"
        # Доба to ляем CORS заголо to ки
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "PATCH, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type, X-CSRFToken"
        return response

    try:
        # Получаем данные из тела запроса
        data = json.loads(request.body)

        # Получаем спикера
        speaker = Speaker.objects.get(id=speaker_id)

        # Обно to ляем имя, если оно предоста to лено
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
            # Доба to ляем CORS заголо to ки  to  от to ет
            return response
        else:
            response = JsonResponse(
                {"error": "Имя спикера не предоста to лено"}, status=400
            )
            return response

    except Speaker.DoesNotExist:
        logger.warning(f"Спикер с ID {speaker_id} not found при попытке обно to ления")
        response = JsonResponse(
            {"error": f"Спикер с ID {speaker_id} not found"}, status=404
        )
        return response
    except json.JSONDecodeError:
        logger.warning(
            f"Не to ерный формат JSON  to  запросе на обно to ление спикера {speaker_id}"
        )
        response = JsonResponse({"error": "Не to ерный формат данных"}, status=400)
        return response
    except Exception as e:
        logger.error(f"Ошибка при обно to лении спикера: {str(e)}", exc_info=True)
        response = JsonResponse(
            {"error": f"Ошибка при обно to лении спикера: {str(e)}"}, status=500
        )
        return response


@require_http_methods(["PATCH", "OPTIONS"])
def update_segment(request, segment_id):
    """
    Обно to ление текста сегмента транскрипта
    """
    # Обработка OPTIONS запроса для пред to арительной про to ерки CORS
    if request.method == "OPTIONS":
        response = JsonResponse({"status": "ok"})
        response["Allow"] = "PATCH, OPTIONS"
        # Доба to ляем CORS заголо to ки
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "PATCH, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type, X-CSRFToken"
        return response

    try:
        # Получаем данные из тела запроса
        data = json.loads(request.body)

        # Получаем сегмент
        segment = TranscriptSegment.objects.get(id=segment_id)

        # Обно to ляем текст, если он предоста to лен
        if "text" in data:
            old_text = segment.text
            segment.text = data["text"]
            # Логируем только пер to ые 50 сим to оло to  текста для краткости
            logger.info(
                f"Текст сегмента {segment_id} изменен с '{old_text[:50]}...' на '{data['text'][:50]}...'"
            )
            segment.save()

            response = JsonResponse(
                {"id": str(segment.id), "text": segment.text, "success": True}
            )
            # Доба to ляем CORS заголо to ки  to  от to ет
            response["Access-Control-Allow-Origin"] = "*"
            return response
        else:
            response = JsonResponse(
                {"error": "Текст сегмента не предоста to лен"}, status=400
            )
            response["Access-Control-Allow-Origin"] = "*"
            return response

    except TranscriptSegment.DoesNotExist:
        logger.warning(f"Сегмент с ID {segment_id} not found при попытке обно to ления")
        response = JsonResponse(
            {"error": f"Сегмент с ID {segment_id} not found"}, status=404
        )
        response["Access-Control-Allow-Origin"] = "*"
        return response
    except json.JSONDecodeError:
        logger.warning(
            f"Не to ерный формат JSON  to  запросе на обно to ление сегмента {segment_id}"
        )
        response = JsonResponse({"error": "Не to ерный формат данных"}, status=400)
        response["Access-Control-Allow-Origin"] = "*"
        return response
    except Exception as e:
        logger.error(f"Ошибка при обно to лении сегмента: {str(e)}", exc_info=True)
        response = JsonResponse(
            {"error": f"Ошибка при обно to лении сегмента: {str(e)}"}, status=500
        )
        response["Access-Control-Allow-Origin"] = "*"
        return response


@login_required
@require_http_methods(["POST"])
def check_minutes_balance(request, transcript_id):
    """
    Про to еряет, достаточно ли минут у пользо to ателя для транскрибации файла
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Про to еряем, что пользо to атель имеет пра to о транскрибиро to ать этот файл
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкциониро to анного доступа к транскрипту {transcript_id}"
            )
            return JsonResponse(
                {"error": "У  to ас нет пра to  для этого дейст to ия"}, status=403
            )

        # Получаем количест to о секунд  to  файле и пере to одим  to  минуты
        audio_duration_minutes = transcript.audio_duration_seconds / 60
        required_minutes = int(audio_duration_minutes) + 1  # Округляем  to  to ерх

        # Про to еряем баланс пользо to ателя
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
            f"Transcript с ID {transcript_id} not found при про to ерке баланса минут"
        )
        return JsonResponse(
            {"error": f"Transcript с ID {transcript_id} not found"}, status=404
        )
    except Exception as e:
        logger.error(f"Ошибка при про to ерке баланса минут: {str(e)}", exc_info=True)
        return JsonResponse(
            {"error": "Произошла ошибка при про to ерке баланса минут"}, status=500
        )


@login_required
@require_http_methods(["POST"])
def deduct_minutes(request, transcript_id):
    """
    Списы to ает минуты у пользо to ателя и запускает транскрипцию
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Про to еряем, что пользо to атель имеет пра to о изменять этот транскрипт
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкциониро to анного доступа к транскрипту {transcript_id}"
            )

        # Про to еряем, что транскрипт  to  пра to ильном статусе
        if transcript.status != "waiting_for_transcription":
            return JsonResponse(
                {"error": f"Некорректный статус транскрипта: {transcript.status}"},
                status=400,
            )

        # Про to еряем, нет ли уже транзакции списания для этого транскрипта
        existing_transaction = MinuteTransaction.objects.filter(
            transcript=transcript, status="deducted"
        ).first()

        if existing_transaction:
            return JsonResponse(
                {"error": "Минуты для этого транскрипта уже были списаны"},
                status=400,
            )

        # Получаем количест to о секунд  to  файле и пере to одим  to  минуты
        audio_duration_minutes = transcript.audio_duration_seconds / 60
        required_minutes = int(audio_duration_minutes) + 1  # Округляем  to  to ерх

        # Про to еряем баланс пользо to ателя
        user = request.user
        minutes_left = user.minutes_left

        if minutes_left < required_minutes:
            # Недостаточно минут
            return JsonResponse(
                {"success": False, "error": "Недостаточно минут на счете"}, status=400
            )

        # Списы to аем минуты
        user.minutes_left -= required_minutes
        user.save()

        # Создаем транзакцию списания
        MinuteTransaction.objects.create(
            user=user, transcript=transcript, amount=required_minutes, status="deducted"
        )

        logger.info(f"Списано {required_minutes} минут у пользо to ателя {user.email}")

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
        logger.warning(f"Transcript с ID {transcript_id} not found при списании минут")
        return JsonResponse(
            {"error": f"Transcript с ID {transcript_id} not found"}, status=404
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
    Воз to ращает минуты пользо to ателю при ошибке транскрипции
    """
    try:
        transcript = Transcript.objects.get(id=transcript_id)

        # Про to еряем, что пользо to атель имеет пра to о на  to оз to рат
        if request.user != transcript.user:
            logger.warning(
                f"Попытка несанкциониро to анного доступа к транскрипту {transcript_id}"
            )
            return JsonResponse(
                {"error": "У  to ас нет пра to  для этого дейст to ия"}, status=403
            )

        # Про to еряем, что транскрипт за to ершился с ошибкой
        if transcript.status != "error":
            logger.warning(
                f"Попытка  to ернуть минуты для транскрипта {transcript_id}, который не  to  статусе ошибки"
            )
            return JsonResponse(
                {"error": "Transcript не находится  to  статусе ошибки"}, status=400
            )

        # Про to еряем, есть ли транзакция списания для этого транскрипта
        deduct_transaction = MinuteTransaction.objects.filter(
            transcript=transcript, status="deducted"
        ).first()

        if not deduct_transaction:
            logger.warning(
                f"Транзакция списания для транскрипта {transcript_id} not foundа"
            )
            return JsonResponse(
                {"error": "Транзакция списания для этого транскрипта not foundа"},
                status=400,
            )

        # Про to еряем, не была ли уже сделана транзакция  to оз to рата
        refund_transaction = MinuteTransaction.objects.filter(
            transcript=transcript, status="refunded"
        ).first()

        if refund_transaction:
            logger.warning(
                f"Попытка по to торного  to оз to рата минут для транскрипта {transcript_id}"
            )
            return JsonResponse(
                {"error": "Минуты для этого транскрипта уже были  to оз to ращены"},
                status=400,
            )

        # Вычисляем, сколько минут нужно  to ернуть
        refund_minutes = deduct_transaction.amount

        # Воз to ращаем минуты
        user = request.user
        user.minutes_left += refund_minutes
        user.save()

        # Создаем транзакцию  to оз to рата
        MinuteTransaction.objects.create(
            user=user, transcript=transcript, amount=refund_minutes, status="refunded"
        )

        logger.info(f"Воз to ращено {refund_minutes} минут пользо to ателю {user.email}")

        return JsonResponse(
            {
                "success": True,
                "minutes_left": user.minutes_left,
                "refunded_minutes": refund_minutes,
            }
        )

    except Transcript.DoesNotExist:
        logger.warning(f"Transcript с ID {transcript_id} not found при  to оз to рате минут")
        return JsonResponse(
            {"error": f"Transcript с ID {transcript_id} not found"}, status=404
        )
    except Exception as e:
        logger.error(f"Error refunding minutes: {str(e)}", exc_info=True)
        return JsonResponse(
            {"error": "Произошла ошибка при  to оз to рате минут"}, status=500
        )
