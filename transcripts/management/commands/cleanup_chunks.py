import datetime
import logging
import os
import shutil
import tempfile

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from transcripts.models import Transcript

logger = logging.getLogger("transcripts")


class Command(BaseCommand):
    help = "Очищает временные файлы и чанки аудио"

    def add_arguments(self, parser):
        parser.add_argument(
            "--transcript-id",
            type=str,
            help="ID транскрипта для очистки (опционально)",
        )

        parser.add_argument(
            "--all",
            action="store_true",
            help="Очистить все временные файлы и чанки",
        )

        parser.add_argument(
            "--older-than",
            type=int,
            default=24,
            help="Очистить файлы старше указанного количества часов (по умолчанию 24)",
        )

        parser.add_argument(
            "--status",
            type=str,
            choices=["processing", "completed", "error", "all"],
            default="completed",
            help="Очистить только файлы с указанным статусом (по умолчанию completed)",
        )

        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Только показать, что будет удалено, без фактического удаления",
        )

    def handle(self, *args, **options):
        transcript_id = options["transcript_id"]
        all_files = options["all"]
        older_than = options["older_than"]
        status = options["status"]
        dry_run = options["dry_run"]

        # Получаем пути к временным директориям
        chunks_dir = settings.FILE_PROCESSING.get(
            "TEMP_CHUNKS_DIR", os.path.join(tempfile.gettempdir(), "wave2words_chunks")
        )

        audio_dir = os.path.join(tempfile.gettempdir(), "wave2words_audio")
        downloads_dir = os.path.join(tempfile.gettempdir(), "wave2words_downloads")

        # Проверяем существование директорий
        dirs_to_check = [
            ("Директория чанков", chunks_dir),
            ("Директория аудио", audio_dir),
            ("Директория скачиваний", downloads_dir),
        ]

        for dir_name, dir_path in dirs_to_check:
            if not os.path.exists(dir_path):
                self.stdout.write(f"{dir_name} не существует: {dir_path}")
                os.makedirs(dir_path, exist_ok=True)
                self.stdout.write(f"Создана директория: {dir_path}")

        # Выводим информацию о текущем использовании диска
        total_size = (
            self._get_dir_size(chunks_dir)
            + self._get_dir_size(audio_dir)
            + self._get_dir_size(downloads_dir)
        )
        self.stdout.write(
            f"Текущий размер временных файлов: {self._format_size(total_size)}"
        )
        self.stdout.write(
            f"  - Чанки: {self._format_size(self._get_dir_size(chunks_dir))}"
        )
        self.stdout.write(
            f"  - Аудиофайлы: {self._format_size(self._get_dir_size(audio_dir))}"
        )
        self.stdout.write(
            f"  - Скачанные файлы: {self._format_size(self._get_dir_size(downloads_dir))}"
        )

        # Если указан конкретный transcript_id
        if transcript_id:
            try:
                transcript = Transcript.objects.get(id=transcript_id)
                self.stdout.write(
                    f"Очистка файлов для транскрипта {transcript.id} ({transcript.name})"
                )

                # Очищаем файлы для указанного транскрипта
                self._cleanup_transcript_files(
                    transcript, chunks_dir, audio_dir, dry_run
                )

            except Transcript.DoesNotExist:
                raise CommandError(f"Транскрипт с ID {transcript_id} не найден")

        # Если требуется очистить все файлы
        elif all_files:
            self.stdout.write("Очистка всех временных файлов")

            if dry_run:
                self.stdout.write(
                    self.style.WARNING("РЕЖИМ СИМУЛЯЦИИ: файлы не будут удалены")
                )

            # Очищаем все директории
            dirs_to_clean = [chunks_dir, audio_dir, downloads_dir]
            for dir_path in dirs_to_clean:
                if os.path.exists(dir_path):
                    if not dry_run:
                        for item in os.listdir(dir_path):
                            item_path = os.path.join(dir_path, item)
                            if os.path.isdir(item_path):
                                shutil.rmtree(item_path)
                            else:
                                os.remove(item_path)
                    self.stdout.write(f"Очищена директория: {dir_path}")

        # В противном случае очищаем файлы по критериям
        else:
            # Определяем дату для фильтрации
            cutoff_date = timezone.now() - datetime.timedelta(hours=older_than)
            self.stdout.write(
                f"Очистка файлов старше {older_than} часов (до {cutoff_date})"
            )

            # Получаем транскрипты для очистки
            transcripts_query = Transcript.objects.filter(created_at__lt=cutoff_date)

            # Фильтруем по статусу, если не выбраны все
            if status != "all":
                transcripts_query = transcripts_query.filter(status=status)

            transcripts = transcripts_query.all()

            if not transcripts:
                self.stdout.write("Нет транскриптов, удовлетворяющих критериям очистки")
                return

            self.stdout.write(f"Найдено {len(transcripts)} транскриптов для очистки")

            # Очищаем файлы для каждого транскрипта
            for transcript in transcripts:
                self._cleanup_transcript_files(
                    transcript, chunks_dir, audio_dir, dry_run
                )

        # Выводим информацию о новом использовании диска
        if not dry_run:
            new_total_size = (
                self._get_dir_size(chunks_dir)
                + self._get_dir_size(audio_dir)
                + self._get_dir_size(downloads_dir)
            )
            saved_space = total_size - new_total_size

            self.stdout.write(
                f"\nНовый размер временных файлов: {self._format_size(new_total_size)}"
            )
            self.stdout.write(f"Освобождено: {self._format_size(saved_space)}")
        else:
            self.stdout.write(
                self.style.WARNING("\nРЕЖИМ СИМУЛЯЦИИ: файлы не были удалены")
            )

    def _cleanup_transcript_files(self, transcript, chunks_dir, audio_dir, dry_run):
        """Очищает файлы для конкретного транскрипта"""
        transcript_id = str(transcript.id)

        # Очищаем директорию с чанками
        transcript_chunks_dir = os.path.join(chunks_dir, transcript_id)
        if os.path.exists(transcript_chunks_dir):
            size = self._get_dir_size(transcript_chunks_dir)
            if not dry_run:
                shutil.rmtree(transcript_chunks_dir)
            self.stdout.write(
                f"  - Удалены чанки для {transcript.name}: {self._format_size(size)}"
            )

        # Очищаем аудиофайл
        for ext in ["mp3", "wav", "ogg"]:
            audio_file = os.path.join(audio_dir, f"{transcript_id}.{ext}")
            if os.path.exists(audio_file):
                size = os.path.getsize(audio_file)
                if not dry_run:
                    os.remove(audio_file)
                self.stdout.write(
                    f"  - Удален аудиофайл {audio_file}: {self._format_size(size)}"
                )

        # Очищаем скачанный файл
        # Здесь мы ищем любой файл, начинающийся с ID транскрипта
        downloads_dir = os.path.join(tempfile.gettempdir(), "wave2words_downloads")
        if os.path.exists(downloads_dir):
            for filename in os.listdir(downloads_dir):
                if filename.startswith(transcript_id):
                    file_path = os.path.join(downloads_dir, filename)
                    size = os.path.getsize(file_path)
                    if not dry_run:
                        os.remove(file_path)
                    self.stdout.write(
                        f"  - Удален скачанный файл {filename}: {self._format_size(size)}"
                    )

    def _get_dir_size(self, path):
        """Возвращает размер директории в байтах"""
        if not os.path.exists(path):
            return 0

        total_size = 0
        for dirpath, dirnames, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                if os.path.exists(fp):
                    total_size += os.path.getsize(fp)

        return total_size

    def _format_size(self, size_bytes):
        """Форматирует размер в байтах в человекочитаемый формат"""
        if size_bytes == 0:
            return "0 B"

        size_names = ("B", "KB", "MB", "GB", "TB", "PB")
        i = 0
        while size_bytes >= 1024 and i < len(size_names) - 1:
            size_bytes /= 1024.0
            i += 1

        return f"{size_bytes:.2f} {size_names[i]}"
