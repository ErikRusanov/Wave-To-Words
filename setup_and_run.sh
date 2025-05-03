#!/bin/bash

# Устанавливаем цвета для вывода
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${YELLOW}Установка зависимостей...${NC}"
pip install -r requirements.txt

echo -e "${YELLOW}Проверка FFmpeg...${NC}"
if ! command -v ffmpeg &> /dev/null
then
    echo -e "${RED}FFmpeg не установлен. Пожалуйста, установите FFmpeg:${NC}"
    echo "Ubuntu/Debian: sudo apt-get install ffmpeg"
    echo "MacOS: brew install ffmpeg"
    echo "Windows: скачайте с https://ffmpeg.org/download.html и добавьте в PATH"
    echo -e "${RED}Без FFmpeg некоторые функции (например, определение длительности аудио) будут работать некорректно!${NC}"
else
    echo -e "${GREEN}FFmpeg установлен!${NC}"
fi

echo -e "${YELLOW}Проверка FFprobe...${NC}"
if ! command -v ffprobe &> /dev/null
then
    echo -e "${RED}FFprobe не установлен. Обычно он устанавливается вместе с FFmpeg.${NC}"
    echo "Ubuntu/Debian: sudo apt-get install ffmpeg"
    echo "MacOS: brew install ffmpeg"
    echo "Windows: скачайте с https://ffmpeg.org/download.html и добавьте в PATH"
    echo -e "${RED}Без FFprobe определение длительности аудио будет использовать запасные методы!${NC}"
else
    echo -e "${GREEN}FFprobe установлен!${NC}"
fi

echo -e "${YELLOW}Проверка настроек S3...${NC}"
if [ ! -f .env ]; then
    echo -e "${RED}Файл .env не найден. Убедитесь, что он существует и содержит настройки S3.${NC}"
else
    if grep -q "S3_ACCESS_KEY=" .env && grep -q "S3_SECRET_KEY=" .env && grep -q "S3_BUCKET_NAME=" .env; then
        echo -e "${GREEN}Настройки S3 найдены в файле .env${NC}"
    else
        echo -e "${RED}Не все необходимые настройки S3 найдены в файле .env.${NC}"
        echo "Убедитесь, что файл .env содержит следующие параметры:"
        echo "S3_ACCESS_KEY, S3_SECRET_KEY, S3_ENDPOINT_URL, S3_REGION, S3_BUCKET_NAME"
    fi
fi

echo -e "${YELLOW}Применение миграций...${NC}"
python manage.py migrate

echo -e "${YELLOW}Запуск сервера Django...${NC}"
echo -e "${GREEN}Сервер запускается на http://127.0.0.1:8000/${NC}"
python manage.py runserver 