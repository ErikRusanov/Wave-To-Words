# Wave to Words

Система для загрузки и обработки аудио/видео файлов.

## Возможности

- Загрузка аудио и видео файлов различных форматов
- Сохранение файлов в S3-совместимое облачное хранилище
- Отображение прогресса загрузки в режиме реального времени
- Определение длительности аудио/видео с помощью FFmpeg
- Параллельное разбиение больших файлов на чанки с использованием многопоточности

## Установка и запуск (Разработка)

1. Клонируйте репозиторий:
   ```
   git clone https://github.com/yourusername/wave-to-words.git
   cd wave-to-words
   ```

2. Создайте файл `.env` на основе шаблона `.env.template`:
   ```
   cp .env.template .env
   ```

3. Заполните необходимые переменные в файле `.env`:
   ```
   DEBUG=True
   SECRET_KEY=django-insecure-your-secret-key
   DATABASE_NAME=wavetodb
   DATABASE_USER=postgres
   DATABASE_PASSWORD=postgres
   DATABASE_HOST=localhost
   DATABASE_PORT=5432
   S3_ACCESS_KEY=ваш_ключ_доступа
   S3_SECRET_KEY=ваш_секретный_ключ
   S3_ENDPOINT_URL=https://ваш_s3_эндпоинт
   S3_REGION=регион
   S3_BUCKET_NAME=имя_бакета
   ```

4. Запустите скрипт установки и запуска:
   ```
   chmod +x setup_and_run.sh
   ./setup_and_run.sh
   ```

## Настройка для продакшн-окружения

Для запуска приложения в продакшн-режиме необходимы дополнительные настройки:

1. Измените следующие параметры в файле `.env`:
   ```
   DEBUG=False
   SECRET_KEY=сгенерированный_безопасный_ключ
   ```

2. Соберите статические файлы:
   ```
   python manage.py collectstatic --noinput
   ```

3. Настройка Whitenoise для обслуживания статических файлов
   - В проекте уже настроен Whitenoise для сжатия и оптимизации статических файлов
   - При запуске с `DEBUG=False` статические файлы будут обслуживаться через Whitenoise
   - Это обеспечивает:
     - Gzip и Brotli сжатие (уменьшение размера файлов на 60-85%)
     - Хэширование имен файлов для эффективного кэширования
     - Оптимизированную доставку статики без необходимости отдельного сервера

4. Запуск с помощью production WSGI-сервера (например, Gunicorn):
   ```
   pip install gunicorn
   gunicorn config.wsgi:application --bind 0.0.0.0:8000
   ```

5. Настройка прокси-сервера (выберите один из вариантов):

   ### Вариант 1: Настройка Caddy (рекомендуется)
   
   Caddy обеспечивает автоматический HTTPS и очень прост в настройке.
   
   Создайте файл `Caddyfile`:
   ```
   your-domain.com {
       # Перенаправление с HTTP на HTTPS происходит автоматически
       
       # Раздача статических файлов
       handle /static/* {
           root * /path/to/wave-to-words/staticfiles
           file_server
       }
       
       # Раздача медиа-файлов
       handle /media/* {
           root * /path/to/wave-to-words/media
           file_server
       }
       
       # Проксирование запросов к Django
       handle {
           reverse_proxy localhost:8000
       }
       
       # Логи
       log {
           output file /var/log/caddy/wave-to-words.log
       }
   }
   ```
   
   Запуск Caddy:
   ```
   caddy run
   ```
   
   ### Вариант 2: Настройка Nginx
   
   ```nginx
   server {
       listen 80;
       server_name your-domain.com;

       location /static/ {
           alias /path/to/your/staticfiles/;
           expires 30d;
       }

       location /media/ {
           alias /path/to/your/media/;
       }

       location / {
           proxy_pass http://127.0.0.1:8000;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
       }
   }
   ```

6. Для автоматического запуска можно использовать systemd:
   ```
   # /etc/systemd/system/wave-to-words.service
   [Unit]
   Description=Wave to Words web application
   After=network.target

   [Service]
   User=www-data
   WorkingDirectory=/path/to/wave-to-words
   ExecStart=/path/to/wave-to-words/venv/bin/gunicorn --workers 3 --bind 0.0.0.0:8000 config.wsgi:application
   Restart=on-failure

   [Install]
   WantedBy=multi-user.target
   ```

7. Активация и запуск сервиса:
   ```
   sudo systemctl enable wave-to-words
   sudo systemctl start wave-to-words
   ```

## Процесс загрузки файлов

Процесс загрузки файлов состоит из нескольких этапов:

1. **Отправка файла на сервер** (0-80% индикатора прогресса)
2. **Загрузка файла в S3 хранилище** (80-100% индикатора прогресса)
3. **Обработка и сохранение информации о файле** (показывается как "Загрузка файла в хранилище...")

Полное завершение загрузки (100%) отображается только после успешной загрузки в S3 хранилище.

## Решение проблем

### Проблемы с определением длительности файлов

Если возникают ошибки при определении длительности:

1. Убедитесь, что FFmpeg и FFprobe установлены:
   ```
   sudo apt-get install ffmpeg libavcodec-extra
   ```

2. Убедитесь, что версии FFmpeg и FFprobe совпадают:
   ```
   ffmpeg -version
   ffprobe -version
   ```

3. Проверьте права на создание временных файлов:
   ```
   chmod +x /tmp
   ```

### Проблемы с загрузкой в S3

1. Проверьте правильность настроек S3 в файле `.env`
2. Убедитесь, что у вас есть права на запись в указанный бакет
3. Проверьте, что бакет существует и доступен
4. Проверьте логи в файле `debug.log` для получения подробной информации об ошибках

### Проблемы с продакшн-окружением

1. Отсутствие статических файлов:
   - Убедитесь, что вы выполнили `python manage.py collectstatic`
   - Проверьте, что Whitenoise добавлен в INSTALLED_APPS и MIDDLEWARE
   - Проверьте пути STATIC_URL и STATIC_ROOT в settings.py

2. Ошибки при запуске Gunicorn:
   - Проверьте логи: `journalctl -u wave-to-words.service`
   - Убедитесь, что все зависимости установлены
   - Проверьте права доступа к папкам проекта

3. Настройка прокси-сервера:
   - При использовании Caddy проверьте синтаксис Caddyfile: `caddy validate`
   - При использовании Nginx проверьте конфигурацию: `nginx -t`
   - Перезапустите сервер после изменений

## Технические детали

### Используемые технологии

- Django: веб-фреймворк
- Boto3: клиент AWS S3
- FFmpeg/FFprobe: определение длительности медиафайлов
- JavaScript: интерфейс загрузки с отображением прогресса

### Логирование

Логи сохраняются в файл `debug.log` и выводятся в консоль. Различные уровни логов имеют разные цвета для удобства отладки.

### Загрузка файлов

При загрузке файлов:
1. Проверяется тип файла и соединение с S3
2. Генерируется уникальный ключ для файла в формате `uploads/user_{email}/{uuid}.{расширение}`
3. Определяется длительность аудио/видео (с использованием FFmpeg)
4. Файл загружается в S3 с отслеживанием прогресса
5. Информация о файле сохраняется в базе данных

## Форматирование кода

Для форматирования кода в проекте используются:
- Python: Black, isort, autoflake
- HTML/CSS/JS: Prettier

### Команда форматирования

```bash
# Форматируйте весь код, исключая Django HTML шаблоны
python manage.py format --skip-templates

# Только проверьте, требуется ли форматирование
python manage.py format --check
```

### Работа с Django HTML шаблонами

При форматировании Prettier может неправильно обрабатывать Django template tags, что приводит к ошибкам в шаблонах.

Основные рекомендации:
1. Используйте флаг `--skip-templates` при запуске команды форматирования
2. Ручное форматирование шаблонов:
   - Убедитесь, что каждый блок Django template начинается с новой строки
   - Используйте правильные отступы и переносы строк между тегами
   - Пример правильного форматирования:

```html
{% extends "base.html" %}

{% block title %}Заголовок страницы{% endblock %}

{% block content %}
  <div>Содержимое страницы</div>
{% endblock %}
```

---

© 2023 Wave to Words

## System Requirements

### Required system packages

Make sure you have the following system packages installed:

```bash
# For Ubuntu/Debian
sudo apt-get update
sudo apt-get install -y ffmpeg

# For CentOS/RHEL
sudo yum install ffmpeg ffmpeg-devel

# For macOS (using Homebrew)
brew install ffmpeg
```

### Python Dependencies

All Python dependencies are listed in `requirements.txt`. Install them using:

```bash
pip install -r requirements.txt
```

## Development Setup

1. Clone the repository
2. Create a virtual environment: `python -m venv venv`
3. Activate the virtual environment:
   - Linux/Mac: `source venv/bin/activate`
   - Windows: `venv\Scripts\activate`
4. Install dependencies: `pip install -r requirements.txt`
5. Create a `.env` file with the following variables:
   ```
   SECRET_KEY=your-secret-key
   DEBUG=True
   DATABASE_NAME=wavetodb
   DATABASE_USER=postgres
   DATABASE_PASSWORD=postgres
   DATABASE_HOST=localhost
   DATABASE_PORT=5432
   ```
6. Run migrations: `python manage.py migrate`
7. Create a superuser: `python manage.py createsuperuser`
8. Start the development server: `python manage.py runserver`

## API Endpoints

### File Upload

**Endpoint**: `/api/transcripts/upload/`  
**Method**: POST  
**Authentication**: Required  
**Description**: Upload an audio or video file for transcription.

The endpoint automatically extracts the file's duration using ffmpeg and generates a unique S3 key for storage.

**Response**: JSON object containing the transcript details.

```json
{
  "id": "uuid",
  "name": "filename.mp3",
  "s3_key": "transcripts/user_email@example.com/uuid.mp3",
  "file_size_bytes": 1234567,
  "audio_duration_seconds": 120,
  "status": "queued"
}
```

## Воркер транскрипции

Система включает фоновый воркер для обработки транскриптов, который может работать как в интерактивном, так и в фоновом (демон) режиме.

### Основные возможности

- Параллельная обработка до 20 транскриптов одновременно (настраивается)
- Фоновый режим работы с отсоединением от терминала
- Непрерывный мониторинг очереди транскриптов
- Автоматическое восстановление после ошибок

### Запуск воркера транскрипции

#### Интерактивный режим

```bash
# Запуск воркера в интерактивном режиме с проверкой очереди каждые 30 секунд
python manage.py run_transcription_worker --interval 30

# Запуск с обработкой до 10 транскриптов одновременно
python manage.py run_transcription_worker --max-workers 10
```

#### Фоновый режим (демон)

```bash
# Запуск воркера в фоновом режиме
python manage.py run_transcription_worker --daemon

# Запуск с пользовательскими настройками
python manage.py run_transcription_worker --daemon --interval 60 --max-workers 20
```

При запуске в фоновом режиме PID процесса сохраняется в файле `transcription_worker.pid` в корневой директории проекта.

#### Обработка локального JSON файла

```bash
# Обработка локального JSON-файла с результатами транскрипции
python manage.py run_transcription_worker --json-file /path/to/transcription_result.json
```

### Управление демоном

```bash
# Остановка работающего демона
kill $(cat transcription_worker.pid)

# Плавная остановка (рекомендуется для корректного завершения)
kill -TERM $(cat transcription_worker.pid)
```

### Мониторинг работы

Для мониторинга работы воркера можно использовать стандартные инструменты:

```bash
# Проверка статуса процесса
ps -p $(cat transcription_worker.pid) -o pid,ppid,cmd,%cpu,%mem,start,etime

# Проверка логов Django (если настроено логирование в файл)
tail -f logs/transcriptions.log
```

### Настройка для production

Для использования воркера в production-окружении рекомендуется настроить systemd сервис:

```ini
# /etc/systemd/system/wave-to-words-worker.service
[Unit]
Description=Wave to Words Transcription Worker
After=network.target

[Service]
User=www-data
WorkingDirectory=/path/to/wave-to-words
ExecStart=/path/to/wave-to-words/venv/bin/python manage.py run_transcription_worker --max-workers 20 --interval 30
Restart=on-failure
Environment="DJANGO_SETTINGS_MODULE=config.settings.production"

[Install]
WantedBy=multi-user.target
```

Активация и запуск сервиса:
```bash
sudo systemctl enable wave-to-words-worker
sudo systemctl start wave-to-words-worker
sudo systemctl status wave-to-words-worker
```

## Работа с большими файлами

Система реализует механизм эффективного разбиения больших файлов на чанки с использованием многопоточности Python:

### Настройка разбиения файлов

Параметры разбиения файлов можно настроить в файле `.env`:

```
# Размер чанка в мегабайтах
FILE_CHUNK_SIZE_MB=5

# Максимальное количество потоков для параллельной обработки
FILE_CHUNKING_MAX_THREADS=4

# Директория для временного хранения чанков
TEMP_CHUNKS_DIR=/path/to/temp/chunks
```

### Использование в коде

```python
from transcripts.utils.file_chunker import chunk_file, FileChunkerError

try:
    # Разбить файл на чанки
    chunk_files = chunk_file(
        input_file='/path/to/large_file.mp3',
        output_dir=None,  # Использовать директорию по умолчанию
        chunk_size_mb=10,  # Указать свой размер чанка
        max_threads=8      # Указать количество потоков
    )
    
    # Обработать каждый чанк
    for chunk_path in chunk_files:
        process_chunk(chunk_path)
        
except FileChunkerError as e:
    print(f"Ошибка при разбиении файла: {str(e)}")
```

### Проверка чанков

Для проверки созданных чанков используйте встроенную Django-команду:

```bash
# Проверить чанки последнего обработанного транскрипта
python manage.py check_chunks latest

# Проверить чанки конкретного транскрипта
python manage.py check_chunks UUID_ТРАНСКРИПТА

# Конвертировать чанки в MP3 для проверки
python manage.py check_chunks latest --convert

# Воспроизвести чанки (требуется ffplay или mpv)
python manage.py check_chunks latest --play
```

Команда покажет информацию о чанках, проверит их корректность и при необходимости 
поможет конвертировать их в формат MP3 для прослушивания.

### Предварительная обработка аудио

Перед разбиением на чанки система автоматически:
1. Извлекает аудио из видеофайлов (если загружено видео)
2. Преобразует аудио в оптимальный формат (mp3 по умолчанию)
3. Разбивает оптимизированный аудиофайл на чанки для параллельной обработки

### Технические требования

Для использования функциональности разбиения файлов требуется:

- Python 3.8+
- FFmpeg для обработки аудио/видео
- Библиотека concurrent.futures (встроена в Python 3.8+)

Установка необходимых компонентов на Ubuntu:

```bash
sudo apt-get update
sudo apt-get install ffmpeg
```

## Удаление временных файлов

Для очистки временных файлов используется Django-команда:

```bash
# Очистить все временные файлы
python manage.py cleanup_chunks --all

# Очистить файлы старше 48 часов
python manage.py cleanup_chunks --older-than 48

# Показать, что будет удалено без фактической очистки
python manage.py cleanup_chunks --all --dry-run
```

Команда очищает:
- Скачанные оригинальные файлы из S3
- Преобразованные аудиофайлы
- Файлы чанков

Подробная документация по очистке доступна в [transcripts/docs/audio_chunking.md](transcripts/docs/audio_chunking.md#автоматическая-очистка-временных-файлов).

### Технические требования

Для использования функциональности разбиения файлов требуется:

- Python 3.8+
- FFmpeg для обработки аудио/видео
- Библиотека concurrent.futures (встроена в Python 3.8+)

Установка необходимых компонентов на Ubuntu:

```bash
sudo apt-get update
sudo apt-get install ffmpeg
```