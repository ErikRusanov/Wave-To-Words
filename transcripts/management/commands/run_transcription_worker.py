import os

from django.conf import settings
from django.core.management.base import BaseCommand

from transcripts.utils.transcription_worker import TranscriptionWorker


class Command(BaseCommand):
    help = "Запуск обработчика транскриптов из очереди"

    def add_arguments(self, parser):
        parser.add_argument(
            "--json-file",
            type=str,
            help="Путь к локальному JSON файлу для обработки без запроса к API",
        )

    def handle(self, *args, **options):
        # Проверяем, указан ли путь к локальному JSON файлу
        json_file = options.get("json_file")

        if json_file:
            self.stdout.write(
                self.style.SUCCESS(f"Обработка локального JSON файла: {json_file}")
            )

            # Создаем воркер и обрабатываем локальный файл
            worker = TranscriptionWorker()
            success = worker.process_local_json(json_file)

            if success:
                self.stdout.write(
                    self.style.SUCCESS(f"Локальный файл {json_file} успешно обработан")
                )
            else:
                self.stdout.write(
                    self.style.ERROR(
                        f"Ошибка при обработке локального файла {json_file}"
                    )
                )
        else:
            self.stdout.write(self.style.SUCCESS("Запуск обработчика транскриптов..."))

            # Создаем и запускаем воркер для обработки очереди
            worker = TranscriptionWorker(batch_size=20)
            processed_count = worker.process_transcripts()

            if processed_count == 0:
                self.stdout.write(self.style.WARNING("Нет транскриптов в очереди"))
            else:
                self.stdout.write(
                    self.style.SUCCESS(f"Обработано {processed_count} транскрипт(ов)")
                )

                # Выводим информацию о директории с результатами транскрипции
                results_dir = os.path.join(settings.BASE_DIR, "transcription_results")
                if os.path.exists(results_dir):
                    # Получаем список файлов в директории
                    json_files = [
                        f for f in os.listdir(results_dir) if f.endswith(".json")
                    ]
                    txt_files = [
                        f for f in os.listdir(results_dir) if f.endswith(".txt")
                    ]

                    self.stdout.write(
                        self.style.SUCCESS(
                            f"Результаты сохранены в директории: {results_dir}"
                        )
                    )
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"JSON файлов: {len(json_files)}, TXT файлов: {len(txt_files)}"
                        )
                    )

                    # Выводим информацию о последних обработанных файлах
                    if json_files:
                        self.stdout.write(self.style.SUCCESS("Последние JSON файлы:"))
                        for file in sorted(json_files, reverse=True)[
                            :5
                        ]:  # Показываем 5 последних файлов
                            file_path = os.path.join(results_dir, file)
                            file_size = os.path.getsize(file_path) / 1024  # размер в KB
                            self.stdout.write(f"  - {file} ({file_size:.1f} KB)")

                    if txt_files:
                        self.stdout.write(self.style.SUCCESS("Последние TXT файлы:"))
                        for file in sorted(txt_files, reverse=True)[
                            :5
                        ]:  # Показываем 5 последних файлов
                            file_path = os.path.join(results_dir, file)
                            file_size = os.path.getsize(file_path) / 1024  # размер в KB
                            self.stdout.write(f"  - {file} ({file_size:.1f} KB)")
