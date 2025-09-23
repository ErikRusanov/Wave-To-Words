import uuid

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from config.utils.admin_notifications import send_transcript_error_email
from transcripts.models import Transcript

User = get_user_model()


class Command(BaseCommand):
    help = "Симулирует критическую ошибку в воркере транскрипций для тестирования email-уведомлений"

    def add_arguments(self, parser):
        parser.add_argument(
            "--error-type",
            type=str,
            choices=["worker", "assemblyai", "json", "s3", "general"],
            default="worker",
            help="Тип ошибки для симуляции",
        )
        parser.add_argument(
            "--user-email",
            type=str,
            help="Email пользователя для создания тестового транскрипта (по умолчанию первый найденный)",
        )

    def handle(self, *args, **options):
        error_type = options["error_type"]
        user_email = options.get("user_email")

        self.stdout.write("🔥 Симуляция критической ошибки в воркере транскрипций...")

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
                name="ТЕСТ - Симуляция ошибки",
                s3_key=f"test-error-simulation/{uuid.uuid4()}.mp3",
                file_size_bytes=1024 * 1024,  # 1MB
                audio_duration_seconds=120,  # 2 минуты
                status="processing",
                processing_started_at=timezone.now(),
            )

            self.stdout.write(f"Создан тестовый транскрипт: {transcript.id}")

            # Симулируем разные типы ошибок
            error_messages = {
                "worker": "Критическая ошибка в воркере: Тестовая ошибка симуляции - исключение в основном цикле обработки",
                "assemblyai": "Ошибка при отправке в AssemblyAI: API ключ недействителен или превышен лимит запросов",
                "json": "Критическая ошибка при обработке JSON: Некорректный формат ответа от AssemblyAI",
                "s3": "Ошибка при работе с AWS S3: Доступ запрещен или файл не найден",
                "general": "Непредвиденная ошибка: Тестовая симуляция общей системной ошибки",
            }

            error_message = error_messages.get(error_type, error_messages["general"])

            # Обновляем статус транскрипта на ошибку
            transcript.status = "error"
            transcript.error_message = error_message
            transcript.processing_completed_at = timezone.now()
            transcript.save()

            self.stdout.write(f"Статус транскрипта изменен на 'error'")
            self.stdout.write(f"Сообщение об ошибке: {error_message}")

            # Отправляем уведомление администратору
            self.stdout.write("📧 Отправка email-уведомления администратору...")

            email_sent = send_transcript_error_email(transcript, error_message)

            if email_sent:
                self.stdout.write(
                    self.style.SUCCESS(
                        "✅ Email-уведомление успешно отправлено администратору!"
                    )
                )
            else:
                self.stdout.write(
                    self.style.WARNING("⚠️ Не удалось отправить email-уведомление")
                )

            # Информация о транскрипте
            self.stdout.write("\n" + "=" * 50)
            self.stdout.write("Информация о созданном тестовом транскрипте:")
            self.stdout.write(f"ID: {transcript.id}")
            self.stdout.write(f"Имя: {transcript.name}")
            self.stdout.write(f"Пользователь: {transcript.user.email}")
            self.stdout.write(f"Статус: {transcript.status}")
            self.stdout.write(f"Ошибка: {transcript.error_message}")
            self.stdout.write(f"S3 ключ: {transcript.s3_key}")
            self.stdout.write("=" * 50)

            # Предложение очистки
            self.stdout.write(f"\n💡 Для очистки тестового транскрипта выполните:")
            self.stdout.write(
                f"python manage.py shell -c \"from transcripts.models import Transcript; Transcript.objects.get(id='{transcript.id}').delete()\""
            )

        except Exception as e:
            self.stdout.write(self.style.ERROR(f"Ошибка при симуляции: {str(e)}"))
