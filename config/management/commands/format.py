import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Format code using black, isort, autoflake, and prettier"

    def add_arguments(self, parser):
        parser.add_argument(
            "--check",
            action="store_true",
            help="Check if files would be reformatted instead of modifying them",
        )
        parser.add_argument(
            "--skip-templates",
            action="store_true",
            help="Skip formatting Django templates to avoid breaking template tags",
        )

    def handle(self, *args, **options):
        check_mode = options.get("check", False)
        skip_templates = options.get("skip_templates", False)

        # Проверка, установлены ли необходимые Python пакеты
        python_packages = ["black", "isort", "autoflake"]
        missing_python_packages = []

        for package in python_packages:
            if importlib.util.find_spec(package) is None:
                missing_python_packages.append(package)

        # Проверка, установлен ли prettier через npm
        npm_packages = ["prettier"]
        missing_npm_packages = []

        for package in npm_packages:
            if not shutil.which(package):
                missing_npm_packages.append(package)

        # Выводим сообщение об ошибке, если отсутствуют пакеты
        if missing_python_packages or missing_npm_packages:
            error_message = ""
            if missing_python_packages:
                error_message += (
                    f"Missing Python packages: {', '.join(missing_python_packages)}. "
                )
                error_message += (
                    "Please install them with: pip install -r requirements-dev.txt\n"
                )

            if missing_npm_packages:
                error_message += (
                    f"Missing npm packages: {', '.join(missing_npm_packages)}. "
                )
                error_message += "Please install them with: npm install -g prettier"

            self.stderr.write(self.style.ERROR(error_message))
            return

        # Определение путей к директориям для форматирования
        base_dir = settings.BASE_DIR

        # Автоматически определяем все приложения Django
        app_dirs = [
            d
            for d in os.listdir(base_dir)
            if os.path.isdir(os.path.join(base_dir, d))
            and not d.startswith(".")
            and d not in ("venv", "env", "node_modules", "static", "media")
        ]

        # Добавляем config к списку директорий
        python_paths = ["config"] + app_dirs

        # Находим и обрабатываем apps.py файлы отдельно
        apps_files = []
        for app_dir in app_dirs:
            apps_file_path = os.path.join(base_dir, app_dir, "apps.py")
            if os.path.exists(apps_file_path):
                apps_files.append(apps_file_path)

        # Проверка и удаление неиспользуемых импортов с помощью autoflake
        self.stdout.write("Running autoflake to remove unused imports...")
        
        # Вначале обрабатываем все файлы, кроме apps.py
        autoflake_cmd = [
            sys.executable,
            "-m",
            "autoflake",
            "--remove-all-unused-imports",
            "--recursive",
            "--remove-unused-variables",
            "--remove-duplicate-keys",
        ]

        if not check_mode:
            autoflake_cmd.append("--in-place")

        # Создаем список всех Python файлов, исключая apps.py
        python_files = []
        for path in python_paths:
            for root, _, files in os.walk(os.path.join(base_dir, path)):
                for file in files:
                    if file.endswith(".py") and file != "apps.py":
                        python_files.append(os.path.join(root, file))

        if python_files:
            autoflake_cmd.extend(python_files)
            self._run_command(autoflake_cmd)

        # Теперь обрабатываем apps.py файлы с защитой импортов сигналов
        for apps_file in apps_files:
            # Читаем содержимое файла
            with open(apps_file, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Проверяем наличие импорта сигналов
            if "import transcripts.signals" in content:
                self.stdout.write(f"Skipping signal import removal in {apps_file}")
                continue
            
            # Если импорта сигналов нет, обрабатываем файл обычным образом
            autoflake_cmd = [
                sys.executable,
                "-m",
                "autoflake",
                "--remove-all-unused-imports",
                "--remove-unused-variables",
                "--remove-duplicate-keys",
            ]
            
            if not check_mode:
                autoflake_cmd.append("--in-place")
            
            autoflake_cmd.append(apps_file)
            self._run_command(autoflake_cmd)

        # Сортировка импортов с помощью isort
        self.stdout.write("Running isort...")
        isort_cmd = [sys.executable, "-m", "isort"]

        if check_mode:
            isort_cmd.append("--check-only")

        isort_cmd.extend(python_paths)
        self._run_command(isort_cmd)

        # Форматирование кода с помощью black
        self.stdout.write("Running black...")
        black_cmd = [sys.executable, "-m", "black"]

        if check_mode:
            black_cmd.append("--check")

        black_cmd.extend(python_paths)
        self._run_command(black_cmd)

        if not skip_templates:
            # Форматирование HTML, CSS, JS файлов с помощью prettier
            self.stdout.write("Running prettier for HTML, CSS, JS files...")

            # Определяем пути для поиска HTML, CSS, JS файлов
            html_css_js_paths = []
            extensions = ["html", "css", "js"]

            # Рекурсивно собираем все файлы с нужным расширением
            for app_dir in app_dirs + ["config"]:
                app_path = Path(base_dir) / app_dir
                for ext in extensions:
                    html_css_js_paths.extend(list(app_path.glob(f"**/*.{ext}")))

            # Исключаем файлы из директории templates, так как они содержат Django-специфичные теги
            html_css_js_paths = [
                p for p in html_css_js_paths if "templates" not in str(p)
            ]

            # Если есть файлы для форматирования
            if html_css_js_paths:
                # Конвертируем пути в строки
                html_css_js_paths_str = [str(p) for p in html_css_js_paths]

                # Формируем команду для prettier
                prettier_cmd = ["prettier"]

                if check_mode:
                    prettier_cmd.append("--check")
                else:
                    prettier_cmd.append("--write")

                # Указываем путь к конфигурационному файлу
                config_path = Path(base_dir) / ".prettierrc.json"
                if config_path.exists():
                    prettier_cmd.extend(["--config", str(config_path)])

                prettier_cmd.extend(html_css_js_paths_str)
                self._run_command(prettier_cmd)
            else:
                self.stdout.write("No HTML, CSS, or JS files found to format.")
        else:
            self.stdout.write(
                self.style.SUCCESS("Skipped formatting Django templates.")
            )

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
            self.stdout.write(f"Running: {' '.join(command)}")
            result = subprocess.run(
                command,
                check=True,
                text=True,
                capture_output=True,
            )
            if result.stdout:
                self.stdout.write(result.stdout)
            return True
        except subprocess.CalledProcessError as e:
            self.stderr.write(self.style.ERROR(f"Command failed: {e.cmd}"))
            if e.stdout:
                self.stdout.write(e.stdout)
            if e.stderr:
                self.stderr.write(self.style.ERROR(e.stderr))
            return False
