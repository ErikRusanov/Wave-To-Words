import uuid

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from config.utils.user_notifications import (
    send_transcription_completed_email,
    send_transcription_error_email,
)
from transcripts.models import Transcript

User = get_user_model()


class Command(BaseCommand):
    help = "Тестирует отправку уведомлений пользователям о статусе транскрибации"

    def add_arguments(self, parser):
        parser.add_argument(
            "--notification-type",
            type=str,
            choices=["success", "error"],
            default="success",
            help="Тип уведомления для тестирования",
        )
        parser.add_argument(
            "--user-email",
            type=str,
            help="Email пользователя для тестирования (по умолчанию первый найденный)",
        )

    def handle(self, *args, **options):
        notification_type = options["notification_type"]
        user_email = options.get("user_email")

        self.stdout.write(
            f"📧 Тестирование уведомлений пользователя о статусе транскрибации..."
        )

        try:
            # Находим пользователя
            if user_email:
                try:
                    user = User.objects.get(email=user_email)
                    self.stdout.write(f"Используем пользователя: {user.email}")
                except User.DoesNotExist:
                    self.stdout.write(
                        self.style.ERROR(f"Пользователь с email {user_email} не найден")
                    )
                    return
            else:
                user = User.objects.first()
                if not user:
                    self.stdout.write(
                        self.style.ERROR(
                            "В системе нет пользователей. Создайте пользователя сначала."
                        )
                    )
                    return
                self.stdout.write(
                    f"Используем первого найденного пользователя: {user.email}"
                )

            # Создаем тестовый транскрипт
            transcript = Transcript.objects.create(
                id=uuid.uuid4(),
                user=user,
                name="ТЕСТ - Уведомление пользователя",
                s3_key=f"test-notification/{uuid.uuid4()}.mp3",
                file_size_bytes=1024 * 1024,  # 1MB
                audio_duration_seconds=120,  # 2 минуты
                status="completed" if notification_type == "success" else "error",
                processing_started_at=timezone.now(),
                completed_at=timezone.now() if notification_type == "success" else None,
            )

            self.stdout.write(f"Создан тестовый транскрипт: {transcript.id}")

            # Отправляем уведомление в зависимости от типа
            if notification_type == "success":
                self.stdout.write("📧 Отправка уведомления об успешном завершении...")

                email_sent = send_transcription_completed_email(transcript)

                if email_sent:
                    self.stdout.write(
                        self.style.SUCCESS(
                            "✅ Уведомление об успешной транскрибации отправлено!"
                        )
                    )
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            "⚠️ Не удалось отправить уведомление об успешной транскрибации"
                        )
                    )
            else:  # error
                self.stdout.write("📧 Отправка уведомления об ошибке...")

                email_sent = send_transcription_error_email(
                    transcript, "Тестовая ошибка для проверки уведомлений"
                )

                if email_sent:
                    self.stdout.write(
                        self.style.SUCCESS(
                            "✅ Уведомление об ошибке транскрибации отправлено!"
                        )
                    )
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            "⚠️ Не удалось отправить уведомление об ошибке"
                        )
                    )

            # Информация о транскрипте
            self.stdout.write("\n" + "=" * 50)
            self.stdout.write("Информация о созданном тестовом транскрипте:")
            self.stdout.write(f"ID: {transcript.id}")
            self.stdout.write(f"Имя: {transcript.name}")
            self.stdout.write(f"Пользователь: {transcript.user.email}")
            self.stdout.write(f"Статус: {transcript.status}")
            self.stdout.write(f"S3 ключ: {transcript.s3_key}")
            self.stdout.write("=" * 50)

            # Предложение очистки
            self.stdout.write(f"\n💡 Для очистки тестового транскрипта выполните:")
            self.stdout.write(
                f"python manage.py shell -c \"from transcripts.models import Transcript; Transcript.objects.get(id='{transcript.id}').delete()\""
            )

        except Exception as e:
            self.stdout.write(self.style.ERROR(f"Ошибка при тестировании: {str(e)}"))
