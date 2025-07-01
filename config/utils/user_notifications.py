import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def send_transcription_completed_email(transcript):
    """
    Отправляет email пользователю об успешном завершении транскрибации

    Args:
        transcript: Объект транскрипции

    Returns:
        bool: True если письмо отправлено успешно, False если нет
    """
    try:
        user = transcript.user
        if not user.email:
            logger.warning(
                f"У пользователя {user.id} нет email для отправки уведомления"
            )
            return False

        # Подготавливаем контекст для шаблона
        audio_duration_minutes = None
        if transcript.audio_duration_seconds:
            audio_duration_minutes = round(transcript.audio_duration_seconds / 60, 1)
            
        email_context = {
            "user_name": user.name,
            "transcript_name": transcript.name,
            "transcript_id": str(transcript.id),
            "audio_duration_minutes": audio_duration_minutes,
            "completed_at": (
                transcript.completed_at.strftime("%d.%m.%Y в %H:%M")
                if transcript.completed_at
                else "недавно"
            ),
            "transcript_url": f"{settings.SITE_URL}/transcripts/{transcript.id}/",
            "site_url": settings.SITE_URL,
            "logo_url": getattr(settings, "COMPANY_LOGO_URL", ""),
            "support_url": getattr(settings, "TELEGRAM_SUPPORT_URL", ""),
        }

        # Рендерим HTML шаблон
        subject = f"✅ Транскрибация завершена: {transcript.name}"
        html_content = render_to_string(
            "emails/transcription_completed.html", email_context
        )

        # Создаем HTML письмо
        email = EmailMultiAlternatives(
            subject=subject,
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )
        email.content_subtype = "html"

        # Отправляем письмо
        email.send()

        logger.info(
            f"Уведомление об успешной транскрибации отправлено пользователю {user.email} для транскрипта {transcript.id}"
        )
        return True

    except Exception as e:
        logger.error(
            f"Ошибка при отправке email об успешной транскрибации пользователю {transcript.user.email}: {str(e)}"
        )
        return False


def send_transcription_error_email(transcript, error_message=None):
    """
    Отправляет email пользователю об ошибке при транскрибации

    Args:
        transcript: Объект транскрипции
        error_message: Дополнительное сообщение об ошибке (необязательно)

    Returns:
        bool: True если письмо отправлено успешно, False если нет
    """
    try:
        user = transcript.user
        if not user.email:
            logger.warning(
                f"У пользователя {user.id} нет email для отправки уведомления"
            )
            return False

        # Подготавливаем контекст для шаблона
        audio_duration_minutes = None
        if transcript.audio_duration_seconds:
            audio_duration_minutes = round(transcript.audio_duration_seconds / 60, 1)
        
        email_context = {
            "user_name": user.name,
            "transcript_name": transcript.name,
            "transcript_id": str(transcript.id),
            "audio_duration_minutes": audio_duration_minutes,
            "error_occurred_at": transcript.updated_at.strftime("%d.%m.%Y в %H:%M"),
            "upload_url": f"{settings.SITE_URL}/transcripts/upload/",
            "site_url": settings.SITE_URL,
            "logo_url": getattr(settings, "COMPANY_LOGO_URL", ""),
            "support_url": getattr(settings, "TELEGRAM_SUPPORT_URL", ""),
            "error_message": error_message
            or "При транскрибации произошла техническая ошибка",
        }

        # Рендерим HTML шаблон
        subject = f"❌ Ошибка транскрибации: {transcript.name}"
        html_content = render_to_string(
            "emails/transcription_error.html", email_context
        )

        # Создаем HTML письмо
        email = EmailMultiAlternatives(
            subject=subject,
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )
        email.content_subtype = "html"

        # Отправляем письмо
        email.send()

        logger.info(
            f"Уведомление об ошибке транскрибации отправлено пользователю {user.email} для транскрипта {transcript.id}"
        )
        return True

    except Exception as e:
        logger.error(
            f"Ошибка при отправке email об ошибке транскрибации пользователю {transcript.user.email}: {str(e)}"
        )
        return False
