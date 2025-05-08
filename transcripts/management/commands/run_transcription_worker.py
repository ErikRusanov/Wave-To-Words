import os
import time
import threading
import signal
import sys

from django.conf import settings
from django.core.management.base import BaseCommand

from transcripts.utils.transcription_worker import TranscriptionWorker


class Command(BaseCommand):
    help = "Запуск обработчика транскриптов из очереди в фоновом режиме"
    
    # Флаг для контроля работы демона
    running = True
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Обработка сигналов для корректного завершения работы
        signal.signal(signal.SIGINT, self.handle_signal)
        signal.signal(signal.SIGTERM, self.handle_signal)
    
    def handle_signal(self, sig, frame):
        """Обработчик сигналов для корректного завершения работы"""
        self.stdout.write(self.style.WARNING('Получен сигнал остановки, завершение работы...'))
        self.running = False

    def add_arguments(self, parser):
        parser.add_argument(
            "--json-file",
            type=str,
            help="Путь к локальному JSON файлу для обработки без запроса к API",
        )
        parser.add_argument(
            "--daemon",
            action="store_true",
            help="Запустить воркер в фоновом режиме как демон",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=60,
            help="Интервал проверки очереди в секундах (по умолчанию 60 секунд)",
        )
        parser.add_argument(
            "--max-workers",
            type=int,
            default=20,
            help="Максимальное количество одновременно обрабатываемых транскриптов (по умолчанию 20)",
        )

    def daemonize(self):
        """Переводит процесс в режим демона"""
        try:
            # Первый fork
            pid = os.fork()
            if pid > 0:
                # Родительский процесс завершается
                sys.exit(0)
        except OSError as e:
            self.stderr.write(f"Ошибка при первом fork: {e}")
            sys.exit(1)

        # Отвязываемся от родительского окружения
        os.chdir('/')
        os.setsid()
        os.umask(0)

        try:
            # Второй fork
            pid = os.fork()
            if pid > 0:
                # Второй родительский процесс завершается
                sys.exit(0)
        except OSError as e:
            self.stderr.write(f"Ошибка при втором fork: {e}")
            sys.exit(1)

        # Перенаправляем стандартные дескрипторы в /dev/null
        with open('/dev/null', 'r') as dev_null:
            os.dup2(dev_null.fileno(), sys.stdin.fileno())
        with open('/dev/null', 'a+') as dev_null:
            os.dup2(dev_null.fileno(), sys.stdout.fileno())
            os.dup2(dev_null.fileno(), sys.stderr.fileno())

        # Записываем PID процесса в файл
        pid_file = os.path.join(settings.BASE_DIR, 'transcription_worker.pid')
        with open(pid_file, 'w') as f:
            f.write(str(os.getpid()))

    def worker_loop(self, interval, max_workers):
        """Основной цикл обработки очереди транскриптов"""
        worker = TranscriptionWorker(batch_size=max_workers, max_workers=max_workers)
        
        while self.running:
            try:
                processed_count = worker.process_transcripts()
                
                if processed_count == 0:
                    self.stdout.write(self.style.WARNING("Нет транскриптов в очереди, ожидание..."))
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
                
                # Ждем указанный интервал перед следующей проверкой очереди
                for _ in range(interval):
                    if not self.running:
                        break
                    time.sleep(1)
                    
            except Exception as e:
                self.stderr.write(self.style.ERROR(f"Ошибка в цикле обработки: {str(e)}"))
                # Ждем перед повторной попыткой в случае ошибки
                time.sleep(10)

    def handle(self, *args, **options):
        # Проверяем, указан ли путь к локальному JSON файлу
        json_file = options.get("json_file")
        daemon_mode = options.get("daemon", False)
        interval = options.get("interval", 60)
        max_workers = options.get("max_workers", 20)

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
            if daemon_mode:
                self.stdout.write(self.style.SUCCESS(f"Запуск обработчика транскриптов в фоновом режиме..."))
                self.stdout.write(self.style.SUCCESS(f"Интервал проверки очереди: {interval} сек, максимальное количество параллельных задач: {max_workers}"))
                self.daemonize()
                # После daemonize stdout уже перенаправлен, вывод будет только в логи
                self.worker_loop(interval, max_workers)
            else:
                self.stdout.write(self.style.SUCCESS(f"Запуск обработчика транскриптов в интерактивном режиме..."))
                self.stdout.write(self.style.SUCCESS(f"Интервал проверки очереди: {interval} сек, максимальное количество параллельных задач: {max_workers}"))
                self.stdout.write(self.style.SUCCESS(f"Для остановки нажмите Ctrl+C"))
                
                # Запускаем основной цикл обработки
                self.worker_loop(interval, max_workers)
