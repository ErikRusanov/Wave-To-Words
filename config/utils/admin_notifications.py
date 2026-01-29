import logging
import traceback
from datetime import datetime

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def send_critical_error_email(error_type, error_message, context=None):
    """
    Send email to admin about critical error.

    Args:
        error_type: Error type (e.g., "Transcription", "System")
        error_message: Error message
        context: Additional context (dict)
    """
    try:
        admin_email = getattr(settings, "ADMIN_EMAIL", None)
        if not admin_email:
            logger.warning(
                "ADMIN_EMAIL not configured in settings, skipping notification"
            )
            return False

        # Prepare context for template
        email_context = {
            "error_type": error_type,
            "error_message": error_message,
            "timestamp": datetime.now().strftime("%m/%d/%Y %H:%M:%S"),
            "logo_url": getattr(settings, "COMPANY_LOGO_URL", ""),
            "context": context or {},
        }

        # Render HTML template
        subject = f"🚨 Critical Error - {error_type}"
        html_content = render_to_string("emails/critical_error.html", email_context)

        # Create HTML email
        email = EmailMultiAlternatives(
            subject=subject,
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[admin_email],
        )
        email.content_subtype = "html"

        # Send email
        email.send()

        logger.info(
            f"Critical error notification sent to admin: {admin_email}"
        )
        return True

    except Exception as e:
        logger.error(f"Error sending email to admin: {str(e)}")
        return False


def send_transcript_error_email(transcript, error_message):
    """
    Send email to admin about transcription error.

    Args:
        transcript: Transcript object
        error_message: Error message
    """
    context = {
        "transcript_id": str(transcript.id),
        "transcript_name": transcript.name,
        "user_email": transcript.user.email,
        "user_name": transcript.user.name,
        "file_size": transcript.file_size_bytes,
        "audio_duration": transcript.audio_duration_seconds,
        "s3_key": transcript.s3_key,
        "created_at": transcript.created_at.strftime("%m/%d/%Y %H:%M:%S"),
    }

    return send_critical_error_email(
        error_type="Transcription Error", error_message=error_message, context=context
    )


class AdminEmailHandler(logging.Handler):
    """
    Custom handler to send critical errors to admin.
    """

    def emit(self, record):
        """
        Send email on ERROR or CRITICAL logs.
        """
        try:
            # Only send ERROR and CRITICAL logs
            if record.levelno >= logging.ERROR:
                # Format error message
                error_message = self.format(record)

                # Add traceback if available
                if record.exc_info:
                    error_message += f"\n\nTraceback:\n{''.join(traceback.format_exception(*record.exc_info))}"

                # Context with log information
                context = {
                    "logger_name": record.name,
                    "module": record.module,
                    "function": record.funcName,
                    "line": record.lineno,
                    "level": record.levelname,
                    "thread": record.thread,
                    "process": record.process,
                }

                # Send notification
                send_critical_error_email(
                    error_type=f"System Error - {record.levelname}",
                    error_message=error_message,
                    context=context,
                )

        except Exception:
            # Don't log errors in handler to avoid recursion
            pass
