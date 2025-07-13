#!/bin/bash
set -e

# Функция для определения количества воркеров gunicorn
calculate_workers() {
    cpu_count=$(nproc)
    # По умолчанию используем 90% доступных ядер для gunicorn
    if [ "$1" = "auto" ]; then
        echo $(( cpu_count * 9 / 10 ))
    else
        echo "$1"
    fi
}

# Функция для определения количества потоков для транскрипций
calculate_max_workers() {
    cpu_count=$(nproc)
    # По умолчанию используем 90% доступных ядер для воркера
    if [ "$1" = "auto" ]; then
        echo $(( cpu_count * 9 / 10 ))
    else
        echo "$1"
    fi
}

# Парсинг аргументов
WORKER_PROCESSES="2"
MAX_WORKERS="20"
INTERVAL="60"

while [[ $# -gt 0 ]]; do
    key="$1"
    case $key in
        --worker-processes)
        WORKER_PROCESSES="$2"
        shift
        shift
        ;;
        --max-workers)
        MAX_WORKERS="$2"
        shift
        shift
        ;;
        --interval)
        INTERVAL="$2"
        shift
        shift
        ;;
        *)
        shift
        ;;
    esac
done

# Расчет количества процессов
if [ "$WORKER_PROCESSES" = "auto" ]; then
    WORKER_PROCESSES=$(calculate_workers "auto")
    echo "Установлено количество воркеров gunicorn: $WORKER_PROCESSES"
fi

# Расчет количества потоков для транскрипций
if [ "$MAX_WORKERS" = "auto" ]; then
    MAX_WORKERS=$(calculate_max_workers "auto")
    echo "Установлено количество потоков для обработки транскрипций: $MAX_WORKERS"
fi

# Проверка FFmpeg
echo "Проверка наличия FFmpeg..."
if ! command -v ffmpeg &> /dev/null; then
    echo "ОШИБКА: FFmpeg не установлен!"
    exit 1
fi
ffmpeg_version=$(ffmpeg -version | head -n1)
echo "Установлен FFmpeg: $ffmpeg_version"

# Выполнение миграций
echo "Применение миграций..."
python manage.py migrate --noinput

# Сбор статических файлов
echo "Сбор статических файлов..."
python manage.py collectstatic --noinput

# Запуск воркера транскрипций в фоновом режиме
echo "Запуск воркера транскрипций в фоновом режиме..."
python manage.py run_transcription_worker --daemon --max-workers $MAX_WORKERS --interval $INTERVAL

# Проверка успешного старта воркера
if [ -f "transcription_worker.pid" ]; then
    worker_pid=$(cat transcription_worker.pid)
    echo "Воркер транскрипций запущен с PID: $worker_pid"
else
    echo "ПРЕДУПРЕЖДЕНИЕ: Не удалось запустить воркер транскрипций!"
fi

# Запуск Gunicorn
echo "Запуск Gunicorn с $WORKER_PROCESSES процессами..."

# Получаем таймауты из переменных окружения или используем значения по умолчанию
GUNICORN_TIMEOUT=${GUNICORN_TIMEOUT:-300}
GUNICORN_GRACEFUL_TIMEOUT=${GUNICORN_GRACEFUL_TIMEOUT:-300}

echo "Таймаут Gunicorn: ${GUNICORN_TIMEOUT} секунд"
echo "Graceful таймаут Gunicorn: ${GUNICORN_GRACEFUL_TIMEOUT} секунд"

exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers $WORKER_PROCESSES \
    --timeout $GUNICORN_TIMEOUT \
    --graceful-timeout $GUNICORN_GRACEFUL_TIMEOUT \
    --keep-alive 2 \
    --access-logfile - \
    --error-logfile - \
    --log-level info 