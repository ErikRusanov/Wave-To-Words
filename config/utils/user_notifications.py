import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def send_transcription_completed_email(transcript):
    """
    Send email to user about successful transcription completion.

    Args:
        transcript: Transcript object

    Returns:
        bool: True if email sent successfully, False otherwise
    """
    try:
        user = transcript.user
        if not user.email:
            logger.warning(
                f"User {user.id} has no email to send notification"
            )
            return False

        # Prepare context for template
        audio_duration_minutes = None
        if transcript.audio_duration_seconds:
            audio_duration_minutes = round(transcript.audio_duration_seconds / 60, 1)

        email_context = {
            "user_name": user.name,
            "transcript_name": transcript.name,
            "transcript_id": str(transcript.id),
            "audio_duration_minutes": audio_duration_minutes,
            "completed_at": (
                transcript.completed_at.strftime("%m/%d/%Y at %H:%M")
                if transcript.completed_at
                else "recently"
            ),
            "transcript_url": f"{settings.SITE_URL}/transcripts/{transcript.id}/",
            "site_url": settings.SITE_URL,
            "logo_url": getattr(settings, "COMPANY_LOGO_URL", ""),
            "support_url": getattr(settings, "TELEGRAM_SUPPORT_URL", ""),
        }

        # Render HTML template
        subject = f"✅ Transcription Completed: {transcript.name}"
        html_content = render_to_string(
            "emails/transcription_completed.html", email_context
        )

        # Create HTML email
        email = EmailMultiAlternatives(
            subject=subject,
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )
        email.content_subtype = "html"

        # Send email
        email.send()

        logger.info(
            f"Transcription completion notification sent to {user.email} for transcript {transcript.id}"
        )
        return True

    except Exception as e:
        logger.error(
            f"Error sending transcription completion email to {transcript.user.email}: {str(e)}"
        )
        return False


def send_transcription_error_email(transcript, error_message=None):
    """
    Send email to user about transcription error.

    Args:
        transcript: Transcript object
        error_message: Additional error message (optional)

    Returns:
        bool: True if email sent successfully, False otherwise
    """
    try:
        user = transcript.user
        if not user.email:
            logger.warning(
                f"User {user.id} has no email to send notification"
            )
            return False

        # Prepare context for template
        audio_duration_minutes = None
        if transcript.audio_duration_seconds:
            audio_duration_minutes = round(transcript.audio_duration_seconds / 60, 1)

        email_context = {
            "user_name": user.name,
            "transcript_name": transcript.name,
            "transcript_id": str(transcript.id),
            "audio_duration_minutes": audio_duration_minutes,
            "error_occurred_at": transcript.updated_at.strftime("%m/%d/%Y at %H:%M"),
            "upload_url": f"{settings.SITE_URL}/transcripts/upload/",
            "site_url": settings.SITE_URL,
            "logo_url": getattr(settings, "COMPANY_LOGO_URL", ""),
            "support_url": getattr(settings, "TELEGRAM_SUPPORT_URL", ""),
            "error_message": error_message
            or "A technical error occurred during transcription",
        }

        # Render HTML template
        subject = f"❌ Transcription Error: {transcript.name}"
        html_content = render_to_string(
            "emails/transcription_error.html", email_context
        )

        # Create HTML email
        email = EmailMultiAlternatives(
            subject=subject,
            body=html_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )
        email.content_subtype = "html"

        # Send email
        email.send()

        logger.info(
            f"Transcription error notification sent to {user.email} for transcript {transcript.id}"
        )
        return True

    except Exception as e:
        logger.error(
            f"Error sending transcription error email to {transcript.user.email}: {str(e)}"
        )
        return False
