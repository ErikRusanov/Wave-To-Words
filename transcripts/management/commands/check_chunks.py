import logging
import os
import subprocess
import tempfile

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from transcripts.models import Transcript
from transcripts.utils.audio import extract_audio_from_file

logger = logging.getLogger("transcripts")


class Command(BaseCommand):
    help = "Проверяет созданные чанки аудиофайлов"

    def add_arguments(self, parser):
        parser.add_argument(
            "transcript_id",
            type=str,
            help='ID транскрипта для проверки или "latest" для последнего',
        )

        parser.add_argument("--play", action="store_true", help="Воспроизвести чанки")

        parser.add_argument(
            "--convert",
            action="store_true",
            help="Конвертировать чанки в mp3 формат для проверки",
        )

    def handle(self, *args, **options):
        transcript_id = options["transcript_id"]
        play_files = options["play"]
        convert_files = options["convert"]

        try:
            # Получаем транскрипт по ID или берем последний созданный
            if transcript_id.lower() == "latest":
                # Берем последний транскрипт со статусом "processing"
                transcript = (
                    Transcript.objects.filter(status="processing")
                    .order_by("-created_at")
                    .first()
                )
                if not transcript:
                    raise CommandError("Не найдено обрабатываемых транскриптов")
            else:
                try:
                    transcript = Transcript.objects.get(id=transcript_id)
                except Transcript.DoesNotExist:
                    raise CommandError(f"Транскрипт с ID {transcript_id} не найден")

            # Определяем путь к директории с чанками
            chunks_dir = settings.FILE_PROCESSING.get(
                "TEMP_CHUNKS_DIR",
                os.path.join(tempfile.gettempdir(), "wave2words_chunks"),
            )
            transcript_chunks_dir = os.path.join(chunks_dir, str(transcript.id))

            # Проверяем существование директории
            if not os.path.isdir(transcript_chunks_dir):
                raise CommandError(
                    f"Директория с чанками не найдена: {transcript_chunks_dir}"
                )

            # Получаем список файлов чанков
            chunks = []
            for filename in os.listdir(transcript_chunks_dir):
                if ".part" in filename and not os.path.isdir(
                    os.path.join(transcript_chunks_dir, filename)
                ):
                    chunks.append(os.path.join(transcript_chunks_dir, filename))

            # Сортируем чанки по номеру
            chunks.sort(key=lambda x: int(x.split(".part")[-1]))

            if not chunks:
                raise CommandError(
                    f"Чанки не найдены в директории: {transcript_chunks_dir}"
                )

            # Выводим информацию о транскрипте и чанках
            self.stdout.write(
                self.style.SUCCESS(
                    f"Транскрипт: {transcript.name} (ID: {transcript.id})"
                )
            )
            self.stdout.write(f"Статус: {transcript.status}")
            self.stdout.write(f"Количество чанков: {len(chunks)}")
            self.stdout.write(f"Директория чанков: {transcript_chunks_dir}")

            # Проверяем первые несколько чанков
            self.stdout.write("\nПроверка чанков:")

            for i, chunk_path in enumerate(chunks[:5]):  # Проверяем первые 5 чанков
                file_size = os.path.getsize(chunk_path)
                is_valid = self._validate_chunk(chunk_path)

                status = (
                    self.style.SUCCESS("OK") if is_valid else self.style.ERROR("ОШИБКА")
                )
                self.stdout.write(
                    f"[{i+1}] {os.path.basename(chunk_path)} - {file_size} байт - {status}"
                )

                # Если нужно конвертировать чанки для проверки
                if convert_files and not is_valid:
                    try:
                        # Конвертируем в mp3 формат
                        convert_dir = os.path.join(transcript_chunks_dir, "converted")
                        os.makedirs(convert_dir, exist_ok=True)

                        output_file = os.path.join(
                            convert_dir, f"{os.path.basename(chunk_path)}.mp3"
                        )
                        extract_audio_from_file(
                            chunk_path, output_file, format="mp3", bitrate="128k"
                        )

                        self.stdout.write(f"   Конвертирован в: {output_file}")
                    except Exception as e:
                        self.stdout.write(
                            self.style.ERROR(f"   Ошибка конвертации: {str(e)}")
                        )

            # Воспроизвести чанки если запрошено
            if play_files:
                self._play_chunks(chunks[:3])  # Воспроизводим первые 3 чанка

            # Где искать переконвертированные чанки
            self.stdout.write("\nДля проверки чанков можно:")
            self.stdout.write(
                f'1. Просмотреть проверочные чанки в директории: {os.path.join(transcript_chunks_dir, "check")}'
            )
            self.stdout.write(
                f'2. Проверить первоначальный преобразованный аудиофайл в директории: {os.path.join(tempfile.gettempdir(), "wave2words_audio")}'
            )
            if convert_files:
                self.stdout.write(
                    f'3. Проверить конвертированные чанки в директории: {os.path.join(transcript_chunks_dir, "converted")}'
                )

        except Exception as e:
            raise CommandError(f"Ошибка при проверке чанков: {str(e)}")

    def _validate_chunk(self, chunk_path):
        """Проверяет, что чанк является корректным аудиофайлом"""
        try:
            if not os.path.exists(chunk_path):
                return False

            if os.path.getsize(chunk_path) == 0:
                return False

            # Проверка через ffprobe
            cmd = [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                chunk_path,
            ]

            process = subprocess.run(
                cmd,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                check=False,
            )

            return process.returncode == 0
        except Exception:
            return False

    def _play_chunks(self, chunk_files):
        """Воспроизводит чанки с помощью ffplay или mpv"""
        for i, chunk_path in enumerate(chunk_files):
            self.stdout.write(
                f"\nВоспроизведение чанка {i+1}: {os.path.basename(chunk_path)}"
            )
            self.stdout.write(
                "Нажмите Ctrl+C для остановки воспроизведения и перехода к следующему чанку"
            )

            try:
                # Пробуем использовать ffplay для воспроизведения
                cmd = ["ffplay", "-nodisp", "-autoexit", chunk_path]
                subprocess.run(cmd)
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"Ошибка воспроизведения: {str(e)}"))

                try:
                    # Пробуем использовать mpv как запасной вариант
                    cmd = ["mpv", "--no-video", chunk_path]
                    subprocess.run(cmd)
                except Exception:
                    self.stdout.write(
                        self.style.ERROR(
                            "Не удалось воспроизвести файл, проверьте что ffplay или mpv установлены."
                        )
                    )
