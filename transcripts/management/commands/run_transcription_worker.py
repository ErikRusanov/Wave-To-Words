from django.core.management.base import BaseCommand

from transcripts.utils.transcription_worker import TranscriptionWorker


class Command(BaseCommand):
    help = "Запуск обработчика транскриптов из очереди"

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("Запуск обработчика транскриптов..."))

        # Создаем и запускаем воркер
        worker = TranscriptionWorker(batch_size=20)
        processed_count = worker.process_transcripts()

        if processed_count == 0:
            self.stdout.write(self.style.WARNING("Нет транскриптов в очереди"))
        else:
            self.stdout.write(
                self.style.SUCCESS(f"Обработано {processed_count} транскрипт(ов)")
            )
