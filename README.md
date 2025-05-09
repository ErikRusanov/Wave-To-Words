# Wave to Words

Система для загрузки и обработки аудио/видео файлов.

## Возможности

- Загрузка аудио и видео файлов различных форматов
- Сохранение файлов в S3-совместимое облачное хранилище
- Отображение прогресса загрузки в режиме реального времени
- Определение длительности аудио/видео с помощью FFmpeg
- Транскрипция аудио/видео файлов с использованием AssemblyAI

## Установка и запуск с использованием Docker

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
   DATABASE_HOST=db
   DATABASE_PORT=5432
   S3_ACCESS_KEY=ваш_ключ_доступа
   S3_SECRET_KEY=ваш_секретный_ключ
   S3_ENDPOINT_URL=https://ваш_s3_эндпоинт
   S3_REGION=регион
   S3_BUCKET_NAME=имя_бакета
   ASSEMBLYAI_API_KEY=ваш_ключ_api
   ```

4. Запустите приложение с помощью Docker Compose:
   ```
   docker-compose up -d
   ```

   Docker Compose автоматически:
   - Создаст и запустит контейнер с PostgreSQL
   - Соберет и запустит контейнер с Django приложением
   - Применит миграции и соберет статические файлы
   - Запустит Gunicorn на порту 8000
   - Запустит воркер транскрипций в фоновом режиме

5. Приложение будет доступно по адресу http://localhost:8000/

## Настройка Docker контейнера

При запуске через Docker Compose вы можете настроить следующие параметры:

- **Количество воркеров Gunicorn**: Контролирует количество процессов Gunicorn
- **Количество потоков для транскрипций**: Контролирует количество параллельных потоков для обработки транскрипций
- **Интервал проверки очереди**: Как часто (в секундах) воркер проверяет наличие новых транскрипций в очереди

По умолчанию контейнер использует 90% доступных CPU ресурсов системы. Для изменения настроек, отредактируйте параметр `command` в `docker-compose.yml`:

```yaml
command: ["--worker-processes", "4", "--max-workers", "10", "--interval", "30"]
```

Варианты параметров:
- `--worker-processes`: Количество процессов Gunicorn (целое число или "auto")
- `--max-workers`: Количество потоков для обработки транскрипций (целое число или "auto")
- `--interval`: Интервал проверки очереди в секундах

## Установка и запуск (Разработка без Docker)

1. Клонируйте репозиторий:
   ```
   git clone https://github.com/yourusername/wave-to-words.git
   cd wave-to-words
   ```

2. Создайте файл `.env` на основе шаблона `.env.template`:
   ```
   cp .env.template .env
   ```

3. Заполните необходимые переменные в файле `.env`

4. Запустите скрипт установки и запуска:
   ```
   chmod +x setup_and_run.sh
   ./setup_and_run.sh
   ```

## Настройка для продакшн-окружения без Docker

Для запуска приложения в продакшн-режиме без Docker необходимы дополнительные настройки:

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

4. Запуск с помощью production WSGI-сервера:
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

## Воркер транскрипции

Система включает фоновый воркер для обработки транскриптов, который может работать как в интерактивном, так и в фоновом (демон) режиме.

### Основные возможности

- Параллельная обработка до 20 транскриптов одновременно (настраивается)
- Фоновый режим работы с отсоединением от терминала
- Непрерывный мониторинг очереди транскриптов
- Автоматическое восстановление после ошибок

### Запуск воркера транскрипции вручную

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

### Проблемы с Docker

1. Если контейнер не запускается:
   ```bash
   # Проверьте логи контейнера
   docker-compose logs web
   ```

2. Для перезапуска с новыми настройками:
   ```bash
   docker-compose down
   docker-compose up -d
   ```

3. Для входа в контейнер и выполнения команд:
   ```bash
   docker-compose exec web bash
   ```

4. Проверка статуса воркера транскрипций:
   ```bash
   docker-compose exec web cat transcription_worker.pid
   ```

## Технические детали

### Используемые технологии

- Django: веб-фреймворк
- Boto3: клиент AWS S3
- FFmpeg/FFprobe: определение длительности медиафайлов
- JavaScript: интерфейс загрузки с отображением прогресса
- AssemblyAI: API для транскрипции аудио

### Логирование

Логи сохраняются в файл `debug.log` и выводятся в консоль. Различные уровни логов имеют разные цвета для удобства отладки.

### Загрузка файлов

При загрузке файлов:
1. Проверяется тип файла и соединение с S3
2. Генерируется уникальный ключ для файла в формате `uploads/user_{email}/{uuid}.{расширение}`
3. Определяется длительность аудио/видео (с использованием FFmpeg)
4. Файл загружается в S3 с отслеживанием прогресса
5. Информация о файле сохраняется в базе данных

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

---

© 2023 Wave to Words