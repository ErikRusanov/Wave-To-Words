import importlib.util
import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Format code using black, isort, and autoflake"

    def add_arguments(self, parser):
        parser.add_argument(
            "--check",
            action="store_true",
            help="Check if files would be reformatted instead of modifying them",
        )

    def handle(self, *args, **options):
        check_mode = options.get("check", False)

        # Проверка, установлены ли необходимые пакеты
        required_packages = ["black", "isort", "autoflake"]
        missing_packages = []

        for package in required_packages:
            if importlib.util.find_spec(package) is None:
                missing_packages.append(package)

        if missing_packages:
            self.stderr.write(
                self.style.ERROR(
                    f"Missing required packages: {', '.join(missing_packages)}. "
                    f"Please install them with: pip install -r requirements-dev.txt"
                )
            )
            return

        # Определение путей к директориям для форматирования
        settings.BASE_DIR
        paths = [
            "config",
            "users",
        ]  # Добавьте здесь другие приложения по мере необходимости

        # Проверка и удаление неиспользуемых импортов с помощью autoflake
        self.stdout.write("Running autoflake...")
        autoflake_cmd = [
            sys.executable,
            "-m",
            "autoflake",
            "--remove-all-unused-imports",
            "--recursive",
            "--remove-unused-variables",
        ]

        if not check_mode:
            autoflake_cmd.append("--in-place")

        autoflake_cmd.extend(paths)
        self._run_command(autoflake_cmd)

        # Сортировка импортов с помощью isort
        self.stdout.write("Running isort...")
        isort_cmd = [sys.executable, "-m", "isort"]

        if check_mode:
            isort_cmd.append("--check-only")

        isort_cmd.extend(paths)
        self._run_command(isort_cmd)

        # Форматирование кода с помощью black
        self.stdout.write("Running black...")
        black_cmd = [sys.executable, "-m", "black"]

        if check_mode:
            black_cmd.append("--check")

        black_cmd.extend(paths)
        self._run_command(black_cmd)

        self.stdout.write(
            self.style.SUCCESS(
                "Code formatting {} successfully.".format(
                    "checked" if check_mode else "completed"
                )
            )
        )

    def _run_command(self, command):
        """Запустить команду и вывести её результат."""
        try:
            result = subprocess.run(
                command,
                check=True,
                text=True,
                capture_output=True,
            )
            if result.stdout:
                self.stdout.write(result.stdout)
        except subprocess.CalledProcessError as e:
            self.stderr.write(self.style.ERROR(f"Command failed: {e.cmd}"))
            if e.stdout:
                self.stdout.write(e.stdout)
            if e.stderr:
                self.stderr.write(self.style.ERROR(e.stderr))
            return False
        return True
