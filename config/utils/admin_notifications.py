import logging
import traceback
from datetime import datetime

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def send_critical_error_email(error_type, error_message, context=None):
    """
    Отправляет email администратору о критической ошибке

    Args:
        error_type: Тип ошибки (например, "Транскрипция", "Система")
        error_message: Сообщение об ошибке
        context: Дополнительный контекст (словарь)
    """
    try:
        admin_email = getattr(settings, "ADMIN_EMAIL", None)
        if not admin_email:
            logger.warning(
                "ADMIN_EMAIL не настроен в settings, пропускаем отправку уведомления"
            )
            return False

        # Подготавливаем контекст для шаблона
        email_context = {
            "error_type": error_type,
            "error_message": error_message,
            "timestamp": datetime.now().strftime("%d.%m.%Y %H:%M:%S"),
            "logo_url": getattr(settings, "COMPANY_LOGO_URL", ""),
            "context": context or {},
        }

        # Рендерим HTML шаблон
        subject = f"🚨 Критическая ошибка - {error_type}"
        html_content = render_to_string("emails/critical_error.html", email_context)

        # Создаем HTML письмо
        email = EmailMultiAlternatives(
            subject=subject,
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[admin_email],
        )
        email.content_subtype = "html"

        # Отправляем письмо
        email.send()

        logger.info(
            f"Уведомление о критической ошибке отправлено администратору: {admin_email}"
        )
        return True

    except Exception as e:
        logger.error(f"Ошибка при отправке email администратору: {str(e)}")
        return False


def send_transcript_error_email(transcript, error_message):
    """
    Отправляет email администратору об ошибке транскрипции

    Args:
        transcript: Объект транскрипции
        error_message: Сообщение об ошибке
    """
    context = {
        "transcript_id": str(transcript.id),
        "transcript_name": transcript.name,
        "user_email": transcript.user.email,
        "user_name": transcript.user.name,
        "file_size": transcript.file_size_bytes,
        "audio_duration": transcript.audio_duration_seconds,
        "s3_key": transcript.s3_key,
        "created_at": transcript.created_at.strftime("%d.%m.%Y %H:%M:%S"),
    }

    return send_critical_error_email(
        error_type="Ошибка транскрипции", error_message=error_message, context=context
    )


class AdminEmailHandler(logging.Handler):
    """
    Кастомный handler для отправки критических ошибок администратору
    """

    def emit(self, record):
        """
        Отправляет email при получении ERROR или CRITICAL логов
        """
        try:
            # Отправляем только ERROR и CRITICAL
            if record.levelno >= logging.ERROR:
                # Формируем сообщение об ошибке
                error_message = self.format(record)

                # Добавляем traceback если есть
                if record.exc_info:
                    error_message += f"\n\nTraceback:\n{''.join(traceback.format_exception(*record.exc_info))}"

                # Контекст с информацией о логе
                context = {
                    "logger_name": record.name,
                    "module": record.module,
                    "function": record.funcName,
                    "line": record.lineno,
                    "level": record.levelname,
                    "thread": record.thread,
                    "process": record.process,
                }

                # Отправляем уведомление
                send_critical_error_email(
                    error_type=f"Системная ошибка - {record.levelname}",
                    error_message=error_message,
                    context=context,
                )

        except Exception:
            # Не логируем ошибки в самом handler'е чтобы избежать рекурсии
            pass
