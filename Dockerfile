FROM python:3.11-slim

WORKDIR /app

# Переменные среды
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Установка системных зависимостей
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    postgresql-client \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Копирование файлов проекта
COPY requirements.txt .

# Установка зависимостей
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir gunicorn

# Копирование остальных файлов
COPY . .

# Скрипт для запуска
RUN chmod +x /app/docker-entrypoint.sh

# Проверка установки FFmpeg
RUN ffmpeg -version

# Порт для Django
EXPOSE 8000

# Запуск через entrypoint скрипт
ENTRYPOINT ["/app/docker-entrypoint.sh"]

# Использовать CMD для передачи параметров в entrypoint скрипт
# По умолчанию воркер будет использовать 90% доступных ресурсов
CMD ["--worker-processes", "auto", "--max-workers", "auto", "--interval", "30"] 