import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse

logger = logging.getLogger(__name__)


def send_user_created_email(user, password):
    """
    Отправляет email пользователю при создании аккаунта через админку

    Args:
        user: Объект пользователя
        password: Пароль пользователя в открытом виде
    """
    try:
        # Формируем URL для входа
        site_url = settings.SITE_URL.rstrip("/")
        login_url = f"{site_url}{reverse('login')}"

        # Контекст для шаблонов
        context = {
            "user_name": user.name,
            "user_email": user.email,
            "user_password": password,
            "login_url": login_url,
            "telegram_support_url": settings.TELEGRAM_SUPPORT_URL,
            "logo_url": settings.COMPANY_LOGO_URL,
        }

        # Рендерим шаблоны
        subject = f"Добро пожаловать в Wave to Words! Ваш аккаунт создан"

        # HTML версия
        html_content = render_to_string("emails/user_created.html", context)

        # Текстовая версия
        text_content = render_to_string("emails/user_created.txt", context)

        # Создаем письмо
        email = EmailMultiAlternatives(
            subject=subject,
            body=text_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )

        # Добавляем HTML версию
        email.attach_alternative(html_content, "text/html")

        # Отправляем письмо
        email.send()

        logger.info(f"Email successfully sent to {user.email} for user {user.name}")
        return True

    except Exception as e:
        logger.error(f"Failed to send email to {user.email}: {str(e)}")
        return False


def send_test_email(recipient_email):
    """
    Отправляет тестовое письмо для проверки настроек SMTP

    Args:
        recipient_email: Email получателя
    """
    try:
        from datetime import datetime

        # Контекст для шаблонов
        context = {
            "logo_url": settings.COMPANY_LOGO_URL,
            "sent_time": datetime.now().strftime("%d.%m.%Y %H:%M:%S"),
            "smtp_host": settings.EMAIL_HOST,
            "smtp_port": settings.EMAIL_PORT,
            "from_email": settings.DEFAULT_FROM_EMAIL,
            "recipient_email": recipient_email,
        }

        # Рендерим шаблоны
        subject = "Тест настроек SMTP - Wave to Words"

        # HTML версия
        html_content = render_to_string("emails/test_email.html", context)

        # Текстовая версия
        text_content = render_to_string("emails/test_email.txt", context)

        # Создаем письмо
        email = EmailMultiAlternatives(
            subject=subject,
            body=text_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient_email],
        )

        # Добавляем HTML версию
        email.attach_alternative(html_content, "text/html")

        # Отправляем письмо
        email.send()

        logger.info(f"Test email successfully sent to {recipient_email}")
        return True

    except Exception as e:
        logger.error(f"Failed to send test email to {recipient_email}: {str(e)}")
        return False
