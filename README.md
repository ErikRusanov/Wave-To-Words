# Wave to Words

Convert any audio or video recording into text in minutes using AI-powered transcription.

## Features

- Upload audio and video files in any format
- Fast and accurate AI transcription using AssemblyAI
- Automatic speaker detection and labeling
- Multi-format export (DOCX, SRT, and more)
- Real-time upload progress tracking
- Secure cloud storage with S3

## Preview

[Watch a demo video](https://www.dropbox.com/scl/fi/a2l4pqrgsd378a2uj4zw8/w2w-preview.mp4?rlkey=jcxq3lekj219zwezl7t8fe5tm&st=mq7oapa2&dl=0)

## Quick Start with Docker

```bash
git clone https://github.com/yourusername/wave-to-words.git
cd wave-to-words
cp .env.template .env
# Edit .env with your configuration
docker-compose up -d
```

The application will be available at `http://localhost:8000/`

## Production Deployment

### Prerequisites

- Docker and Docker Compose
- PostgreSQL database (or use Docker)
- S3-compatible storage bucket
- AssemblyAI API key

### Environment Configuration

Create a `.env` file with the following variables:

```env
DEBUG=False
SECRET_KEY=your-secure-secret-key
DATABASE_NAME=wavetodb
DATABASE_USER=postgres
DATABASE_PASSWORD=secure-password
DATABASE_HOST=localhost
DATABASE_PORT=5432
S3_ACCESS_KEY=your-s3-access-key
S3_SECRET_KEY=your-s3-secret-key
S3_ENDPOINT_URL=https://s3.amazonaws.com
S3_REGION=us-east-1
S3_BUCKET_NAME=your-bucket-name
ASSEMBLYAI_API_KEY=your-assemblyai-key
SITE_URL=https://yourdomain.com
ADMIN_EMAIL=admin@yourdomain.com
```

### Running with Gunicorn

```bash
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 4
```

### Nginx Reverse Proxy

```nginx
server {
    listen 80;
    server_name yourdomain.com;

    location /static/ {
        alias /path/to/staticfiles/;
        expires 30d;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

## Configuration

### Database

The application uses PostgreSQL by default. Configure connection in `.env`:

```env
DATABASE_HOST=your-db-host
DATABASE_NAME=wavetodb
DATABASE_USER=postgres
DATABASE_PASSWORD=your-password
```

### Storage

AWS S3 or S3-compatible services (MinIO, DigitalOcean Spaces, etc.):

```env
S3_ACCESS_KEY=your-key
S3_SECRET_KEY=your-secret
S3_ENDPOINT_URL=https://s3.amazonaws.com
S3_BUCKET_NAME=your-bucket
```

### Email

For sending transcription notifications:

```env
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your-email@gmail.com
EMAIL_HOST_PASSWORD=your-app-password
DEFAULT_FROM_EMAIL=your-email@gmail.com
```

## System Requirements

- Python 3.10+
- PostgreSQL 12+
- FFmpeg (for audio processing)
- 2GB+ RAM
- Internet connection for transcription API

### Install FFmpeg

```bash
# Ubuntu/Debian
sudo apt-get install ffmpeg

# macOS
brew install ffmpeg

# Windows (using Chocolatey)
choco install ffmpeg
```

## API Usage

### Upload File

**Endpoint**: `POST /transcripts/upload/`
**Authentication**: Required

Upload an audio or video file:

```bash
curl -X POST \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -F "file=@audio.mp3" \
  https://yourdomain.com/transcripts/upload/
```

**Response**:
```json
{
  "id": "uuid",
  "name": "audio.mp3",
  "status": "queued",
  "audio_duration_seconds": 120
}
```
