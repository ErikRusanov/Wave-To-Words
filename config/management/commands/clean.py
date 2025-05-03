import os
import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Clean temporary files and directories"

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be deleted without actually deleting files",
        )
        parser.add_argument(
            "--verbose",
            action="store_true",
            help="Show more detailed information about the cleaning process",
        )

    def handle(self, *args, **options):
        dry_run = options.get("dry_run", False)
        verbose = options.get("verbose", False)

        project_root = settings.BASE_DIR

        # Список директорий и шаблонов файлов для удаления
        items_to_clean = [
            # Кэш Python
            Path("**/__pycache__"),
            Path("**/*.pyc"),
            Path("**/*.pyo"),
            Path("**/*.pyd"),
            # Тестовые артефакты
            Path(".pytest_cache"),
            Path("htmlcov"),
            Path(".coverage"),
            Path("**/.coverage.*"),
            Path(".tox"),
            # Другие временные файлы
            Path("**/.*.swp"),
            Path("**/*~"),
        ]

        # Найти все файлы и директории для удаления
        files_to_delete = []
        dirs_to_delete = []

        for pattern in items_to_clean:
            if "**" in str(pattern):
                # Рекурсивный поиск
                for path in Path(project_root).glob(str(pattern)):
                    # Исключаем директорию venv
                    if "venv" not in path.parts:
                        if path.is_file():
                            files_to_delete.append(path)
                        elif path.is_dir():
                            dirs_to_delete.append(path)
            else:
                # Поиск только в корне проекта
                path = Path(project_root) / pattern
                if path.exists():
                    if path.is_file():
                        files_to_delete.append(path)
                    elif path.is_dir():
                        dirs_to_delete.append(path)

        # Сортировка для более предсказуемого вывода
        files_to_delete.sort()
        # Сортировка директорий по глубине (чтобы сначала удалять вложенные директории)
        dirs_to_delete.sort(key=lambda x: len(str(x).split(os.sep)), reverse=True)

        # Вывод информации
        if files_to_delete or dirs_to_delete:
            if dry_run:
                self.stdout.write(
                    self.style.WARNING("DRY RUN: No files will be deleted.")
                )

            # Удаление файлов
            for path in files_to_delete:
                rel_path = path.relative_to(project_root)
                if verbose or dry_run:
                    self.stdout.write(
                        f'{"Would delete" if dry_run else "Deleting"} file: {rel_path}'
                    )
                if not dry_run:
                    try:
                        path.unlink()
                    except Exception as e:
                        self.stderr.write(
                            self.style.ERROR(f"Error deleting {rel_path}: {e}")
                        )

            # Удаление директорий
            for path in dirs_to_delete:
                rel_path = path.relative_to(project_root)
                if verbose or dry_run:
                    self.stdout.write(
                        f'{"Would delete" if dry_run else "Deleting"} directory: {rel_path}'
                    )
                if not dry_run:
                    try:
                        shutil.rmtree(path)
                    except Exception as e:
                        self.stderr.write(
                            self.style.ERROR(f"Error deleting {rel_path}: {e}")
                        )

            message = "{} {} files and {} directories".format(
                "Would clean" if dry_run else "Cleaned",
                len(files_to_delete),
                len(dirs_to_delete),
            )
            self.stdout.write(self.style.SUCCESS(message))
        else:
            self.stdout.write("No files to clean.")
