from django.conf import settings
from django.core.management.base import BaseCommand

from users.utils import send_test_email


class Command(BaseCommand):
    help = "Тестирует настройки SMTP отправкой тестового письма"

    def add_arguments(self, parser):
        parser.add_argument(
            "email", type=str, help="Email адрес для отправки тестового письма"
        )

    def handle(self, *args, **options):
        recipient_email = options["email"]

        self.stdout.write(f"Отправка тестового письма на {recipient_email}...")

        try:
            # Проверим настройки
            self.stdout.write("Проверка настроек SMTP:")
            self.stdout.write(f"  EMAIL_HOST: {settings.EMAIL_HOST}")
            self.stdout.write(f"  EMAIL_PORT: {settings.EMAIL_PORT}")
            self.stdout.write(f"  EMAIL_USE_SSL: {settings.EMAIL_USE_SSL}")
            self.stdout.write(f"  EMAIL_USE_TLS: {settings.EMAIL_USE_TLS}")
            self.stdout.write(f"  EMAIL_HOST_USER: {settings.EMAIL_HOST_USER}")
            self.stdout.write(f"  DEFAULT_FROM_EMAIL: {settings.DEFAULT_FROM_EMAIL}")

            # Отправим тестовое письмо
            success = send_test_email(recipient_email)

            if success:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"✅ Тестовое письмо успешно отправлено на {recipient_email}"
                    )
                )
            else:
                self.stdout.write(
                    self.style.ERROR(
                        f"❌ Не удалось отправить тестовое письмо на {recipient_email}"
                    )
                )

        except Exception as e:
            self.stdout.write(self.style.ERROR(f"❌ Ошибка при отправке: {str(e)}"))
