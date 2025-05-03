# Wave to Words

Система для загрузки и обработки аудио/видео файлов.

## Возможности

- Загрузка аудио и видео файлов различных форматов
- Сохранение файлов в S3-совместимое облачное хранилище
- Отображение прогресса загрузки в режиме реального времени
- Определение длительности аудио/видео с помощью FFmpeg

## Установка и запуск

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