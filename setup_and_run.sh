#!/bin/bash

# Устанавливаем цвета для вывода
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${YELLOW}Установка зависимостей...${NC}"
pip install -r requirements.txt

echo -e "${YELLOW}Проверка FFmpeg...${NC}"
if ! command -v ffmpeg &> /dev/null
then
    echo -e "${YELLOW}FFmpeg не установлен. Пожалуйста, установите FFmpeg:${NC}"
    echo "Ubuntu/Debian: sudo apt-get install ffmpeg"
    echo "MacOS: brew install ffmpeg"
    echo "Windows: скачайте с https://ffmpeg.org/download.html и добавьте в PATH"
else
    echo -e "${GREEN}FFmpeg установлен!${NC}"
fi

echo -e "${YELLOW}Применение миграций...${NC}"
python manage.py migrate

echo -e "${YELLOW}Запуск сервера Django...${NC}"
echo -e "${GREEN}Сервер запускается на http://127.0.0.1:8000/${NC}"
python manage.py runserver 