#!/bin/bash
set -e

# Цвета для вывода
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Флаг успешной локальной проверки
LOCAL_CHECK_PASSED=false

# Флаг инициализации (создание суперпользователя)
INIT_SUPERUSER=false

# Флаг для копирования только .env файла
ENV_ONLY=false

# Путь к приложению на удаленном сервере (по умолчанию)
REMOTE_APP_PATH="/home/admin/app"

# Функция вывода информации
info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

# Функция вывода успешно выполненной операции
success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

# Функция вывода предупреждения
warn() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

# Функция вывода ошибки
error() {
    echo -e "${RED}[ERROR]${NC} $1"
    exit 1
}

# Функция проверки статуса команды
check_status() {
    if [ $? -eq 0 ]; then
        success "$1"
    else
        error "$2"
    fi
}

# Функция для отображения помощи
show_help() {
    echo "Использование: $0 [ОПЦИИ]"
    echo ""
    echo "Опции:"
    echo "  -l, --local       Только локальное развертывание"
    echo "  -d, --deploy      Локальное развертывание и удаленный деплой"
    echo "  -i, --init        Инициализация (создание суперпользователя)"
    echo "  -p, --app-path    Путь к приложению на удаленном сервере (по умолчанию: $REMOTE_APP_PATH)"
    echo "  -e, --env-only    Только скопировать .env файл с сервера для локальной сборки"
    echo "  -h, --help        Показать эту справку"
    echo ""
    echo "Примеры:"
    echo "  $0 --local                   # Только локальное развертывание"
    echo "  $0 --deploy user@server.com  # Локальное развертывание и деплой на указанный сервер"
    echo "  $0 --deploy user@server.com --init  # Деплой с созданием суперпользователя"
    echo "  $0 --deploy user@server.com --app-path /opt/myapp  # Деплой с указанием пути на сервере"
    echo "  $0 --env-only user@server.com  # Скопировать только .env с сервера для последующей сборки"
    echo ""
}

# Функция ожидания с проверкой каждую секунду
wait_for_condition() {
    local command="$1"
    local success_message="$2"
    local error_message="$3"
    local timeout="$4"
    
    local counter=0
    info "Ожидание: $success_message (таймаут $timeout сек)..."
    
    while [ $counter -lt $timeout ]; do
        if eval "$command"; then
            success "$success_message"
            return 0
        fi
        
        counter=$((counter + 1))
        sleep 1
        echo -n "." # Индикатор прогресса
    done
    
    echo "" # Перевод строки после индикатора
    warn "$error_message (превышен таймаут $timeout сек)"
    return 1
}

# Функция для локального развертывания
local_deployment() {
    info "Начинаем локальное развертывание..."
    
    # Проверка наличия docker и docker-compose
    if ! command -v docker &> /dev/null; then
        error "Docker не установлен. Пожалуйста, установите Docker для продолжения."
    fi
    
    if ! command -v docker-compose &> /dev/null; then
        error "Docker Compose не установлен. Пожалуйста, установите Docker Compose для продолжения."
    fi
    
    # Остановка контейнеров, если они запущены
    info "Останавливаем запущенные контейнеры..."
    docker-compose down 2>/dev/null || true
    
    # Удаляем старые образы для полной пересборки с новыми настройками
    info "Удаляем старые образы для пересборки с новыми настройками таймаутов..."
    docker-compose rm -f 2>/dev/null || true
    
    # Сборка и запуск контейнеров
    info "Собираем и запускаем контейнеры с новыми настройками таймаутов..."
    info "Новые настройки: timeout=300s, graceful-timeout=300s"
    docker-compose up -d --build --force-recreate
    check_status "Контейнеры успешно собраны и запущены" "Ошибка при сборке и запуске контейнеров"
    
    # Ожидание запуска контейнеров с дополнительной проверкой PID-файла
    info "Ожидание полного запуска контейнеров и инициализации приложения..."
    sleep 15
    
    # Переменная для отслеживания всех проверок
    local all_checks_passed=true
    
    # Проверка работоспособности web-сервиса
    info "Проверка работоспособности web-сервиса..."
    if curl -s http://localhost:8000 > /dev/null; then
        success "Web-сервис успешно отвечает по адресу http://localhost:8000"
    else
        warn "Web-сервис не отвечает. Проверьте логи с помощью команды 'docker-compose logs web'"
        all_checks_passed=false
    fi
    
    # Проверка работы воркера транскрипций - улучшенная версия
    info "Проверка работы воркера транскрипций..."
    
    # Проверяем наличие записи в логах о запуске воркера
    worker_log=$(docker-compose logs web | grep -E "Воркер транскрипций запущен с PID: [0-9]+" | wc -l)
    
    if [ "$worker_log" -gt 0 ]; then
        success "Воркер транскрипций запущен согласно логам"
        worker_running=true
    else
        # Если в логах нет информации, проверяем PID-файл с повторными попытками
        if wait_for_condition "docker-compose exec web bash -c '[ -f transcription_worker.pid ]'" "PID-файл воркера найден" "PID-файл воркера не найден" 10; then
            # Проверяем процесс по PID
            worker_process=$(docker-compose exec web bash -c "ps aux | grep -v grep | grep 'run_transcription_worker' | wc -l")
            
            if [ "$worker_process" -gt 0 ]; then
                success "Процесс воркера транскрипций найден в списке процессов"
                worker_running=true
            else
                warn "Процесс воркера транскрипций не найден в списке процессов. Проверьте логи."
                all_checks_passed=false
            fi
        else
            # Дополнительная проверка процесса без PID-файла
            worker_process=$(docker-compose exec web bash -c "ps aux | grep -v grep | grep 'run_transcription_worker' | wc -l")
            
            if [ "$worker_process" -gt 0 ]; then
                success "Процесс воркера транскрипций найден, но PID-файл не обнаружен"
                worker_running=true
            else
                warn "Воркер транскрипций не запущен или работает некорректно. Проверьте логи с помощью команды 'docker-compose logs web'"
                all_checks_passed=false
            fi
        fi
    fi
    
    # Создание суперпользователя в локальном окружении, если запрошено
    if [ "$INIT_SUPERUSER" = true ] && [ "$1" != "deploy" ]; then
        create_superuser "web"
    fi
    
    # Выводим информацию о запущенных контейнерах
    info "Информация о запущенных контейнерах:"
    docker-compose ps
    
    if [ "$all_checks_passed" = true ]; then
        success "Локальное развертывание завершено успешно! Все проверки пройдены."
        LOCAL_CHECK_PASSED=true
    else
        warn "Локальное развертывание завершено, но некоторые проверки не пройдены. Деплой на сервер не будет выполнен."
        if [ "$1" = "deploy" ]; then
            # Если мы запускаем как часть деплоя и проверки не прошли, выходим с ошибкой
            error "Локальные проверки не пройдены. Исправьте проблемы перед деплоем."
        fi
    fi
}

# Функция создания суперпользователя
create_superuser() {
    local container="$1"
    
    info "Создание суперпользователя Django..."
    
    # Получаем данные суперпользователя
    echo -e "${YELLOW}Введите имя суперпользователя Django:${NC}"
    read -r superuser_name
    
    if [ -z "$superuser_name" ]; then
        warn "Имя не указано. Используется имя по умолчанию: admin"
        superuser_name="admin"
    fi
    
    echo -e "${YELLOW}Введите email для суперпользователя Django:${NC}"
    read -r superuser_email
    
    if [ -z "$superuser_email" ]; then
        warn "Email не указан. Используется email по умолчанию: admin@example.com"
        superuser_email="admin@example.com"
    fi
    
    echo -e "${YELLOW}Введите пароль для суперпользователя Django:${NC}"
    read -r superuser_password
    
    if [ -z "$superuser_password" ]; then
        error "Пароль не может быть пустым. Пожалуйста, запустите создание суперпользователя заново."
    fi
    
    if [ "$container" = "web" ]; then
        # Для локального контейнера - используем createsuperuser
        echo -e "${YELLOW}Создаем суперпользователя с помощью команды Django...${NC}"
        
        # Создаем скрипт для создания суперпользователя с нужными переменными окружения
        cat > /tmp/create_superuser.sh << EOF
#!/bin/bash
# Установка переменных окружения для пропуска интерактивных вопросов
export DJANGO_SUPERUSER_EMAIL="$superuser_email"
export DJANGO_SUPERUSER_PASSWORD="$superuser_password"

# Запускаем команду с именем пользователя
python manage.py createsuperuser --noinput --name=$superuser_name
EOF

        chmod +x /tmp/create_superuser.sh
        
        # Копируем и выполняем скрипт в контейнере
        docker cp /tmp/create_superuser.sh wave-to-words-web:/tmp/create_superuser.sh
        docker-compose exec -T web bash /tmp/create_superuser.sh
        
        # Удаляем временный скрипт
        rm /tmp/create_superuser.sh
        docker-compose exec -T web rm /tmp/create_superuser.sh 2>/dev/null || true
    else
        # Для удаленного сервера
        local server="$container"
        
        echo -e "${YELLOW}Создаем суперпользователя на сервере с помощью команды Django...${NC}"
        
        # Создаем локальный скрипт для создания суперпользователя
        cat > /tmp/create_superuser.sh << EOF
#!/bin/bash
# Установка переменных окружения для пропуска интерактивных вопросов
export DJANGO_SUPERUSER_EMAIL="$superuser_email"
export DJANGO_SUPERUSER_PASSWORD="$superuser_password"

# Запускаем команду с именем пользователя
python manage.py createsuperuser --noinput --name=$superuser_name
EOF

        chmod +x /tmp/create_superuser.sh
        
        # Копируем скрипт на сервер
        scp /tmp/create_superuser.sh "$server:/tmp/create_superuser.sh"
        
        # Копируем скрипт в контейнер и выполняем его
        ssh "$server" "cd $REMOTE_APP_PATH && docker cp /tmp/create_superuser.sh wave-to-words-web:/tmp/create_superuser.sh"
        ssh "$server" "cd $REMOTE_APP_PATH && docker-compose exec -T web bash /tmp/create_superuser.sh"
        
        # Удаляем временные файлы
        ssh "$server" "rm /tmp/create_superuser.sh" 2>/dev/null || true
        ssh "$server" "cd $REMOTE_APP_PATH && docker-compose exec -T web rm /tmp/create_superuser.sh" 2>/dev/null || true
        rm /tmp/create_superuser.sh
    fi
    
    success "Процесс создания суперпользователя завершен"
}

# Функция для копирования .env файла с сервера
copy_env_from_server() {
    local server=$1
    
    if [ -z "$server" ]; then
        error "Не указан адрес сервера. Пример использования: $0 --env-only user@server.com"
    fi
    
    info "Копирование .env файла с сервера $server..."
    
    # Проверка доступности сервера
    info "Проверка SSH-соединения с сервером..."
    ssh -o ConnectTimeout=5 "$server" "echo 'SSH-соединение установлено'" > /dev/null
    check_status "SSH-соединение с сервером установлено" "Не удалось установить SSH-соединение с сервером"
    
    # Проверяем наличие .env на сервере
    env_check=$(ssh "$server" "[ -f $REMOTE_APP_PATH/.env ] && echo 'exists' || echo 'not exists'")
    if [ "$env_check" = "not exists" ]; then
        error "Файл .env не найден на сервере по пути $REMOTE_APP_PATH/.env"
    fi
    
    # Создаем резервную копию локального .env файла, если он существует
    if [ -f ".env" ]; then
        info "Создание резервной копии локального .env файла..."
        cp .env .env.backup.$(date +%Y%m%d%H%M%S)
        check_status "Резервная копия .env создана" "Не удалось создать резервную копию .env"
    fi
    
    # Копируем .env с сервера
    scp "$server:$REMOTE_APP_PATH/.env" .env
    check_status ".env файл успешно скопирован с сервера" "Не удалось скопировать .env файл с сервера"
    
    success "Файл .env успешно скопирован с сервера и готов для использования при локальной сборке."
    
    if [ "$ENV_ONLY" = true ]; then
        info "Операция --env-only завершена. Теперь вы можете запустить сборку локально с продакшн настройками."
        exit 0
    fi
}

# Функция для удаленного деплоя
remote_deployment() {
    local server=$1
    local image_name="wave-to-words"
    local image_tag=$(date +%Y%m%d%H%M%S)
    
    if [ -z "$server" ]; then
        error "Не указан адрес сервера. Пример использования: $0 --deploy user@server.com"
    fi
    
    # Проверяем, что локальные тесты прошли успешно
    if [ "$LOCAL_CHECK_PASSED" != true ]; then
        error "Локальные проверки не пройдены. Деплой на сервер отменен."
    fi
    
    info "Начинаем удаленный деплой на сервер $server..."
    info "Путь к приложению на сервере: $REMOTE_APP_PATH"
    
    # Проверка доступности сервера
    info "Проверка SSH-соединения с сервером..."
    ssh -o ConnectTimeout=5 "$server" "echo 'SSH-соединение установлено'" > /dev/null
    check_status "SSH-соединение с сервером установлено" "Не удалось установить SSH-соединение с сервером"

    # Создаем основную директорию на сервере и устанавливаем права доступа
    info "Создание основной директории приложения на сервере..."
    ssh "$server" "sudo mkdir -p \"$REMOTE_APP_PATH\""
    ssh "$server" "sudo chown -R \$(whoami):\$(whoami) \"$REMOTE_APP_PATH\""
    ssh "$server" "sudo chmod -R 755 \"$REMOTE_APP_PATH\""
    check_status "Основная директория приложения создана" "Не удалось создать основную директорию приложения"
    
    # Создаем директории для статики на сервере
    info "Создаем директории для статики и медиа на сервере..."
    # Используем sudo для создания директорий
    ssh "$server" "sudo mkdir -p \"$REMOTE_APP_PATH/static/css\" \"$REMOTE_APP_PATH/static/js\" \"$REMOTE_APP_PATH/static/images\" \"$REMOTE_APP_PATH/media\" \"$REMOTE_APP_PATH/transcription_results\""
    # Устанавливаем владельца директорий как текущего пользователя
    ssh "$server" "sudo chown -R \$(whoami):\$(whoami) \"$REMOTE_APP_PATH/static\" \"$REMOTE_APP_PATH/media\" \"$REMOTE_APP_PATH/transcription_results\""
    # Устанавливаем права доступа
    ssh "$server" "sudo chmod -R 755 \"$REMOTE_APP_PATH/static\" \"$REMOTE_APP_PATH/media\" \"$REMOTE_APP_PATH/transcription_results\""
    check_status "Директории для статики и медиа созданы на сервере" "Ошибка при создании директорий для статики и медиа"

    # Создаем производственный docker-compose файл
    info "Создание производственного docker-compose файла..."
    # Создаем временный файл и заменяем блок 'build' на 'image'
    cat docker-compose.yml | sed '/  web:/,/    container_name:/ {
      s/    build:/    image: '"${image_name}:${image_tag}"'/
      /      context:/d
      /      dockerfile:/d
    }' > /tmp/docker-compose.prod.yml
    check_status "Производственный docker-compose файл создан" "Ошибка при создании docker-compose файла"

    # Сохраняем образ Docker в файл для переноса на сервер
    info "Создание Docker образа для переноса на сервер..."
    docker tag monolith_web ${image_name}:${image_tag}
    check_status "Docker образ успешно создан" "Ошибка при создании Docker образа"
    
    info "Сохранение Docker образа в файл..."
    docker save -o /tmp/${image_name}-${image_tag}.tar ${image_name}:${image_tag}
    check_status "Docker образ успешно сохранен в файл" "Ошибка при сохранении Docker образа в файл"

    # Копируем Docker образ
    info "Копирование Docker образа на сервер..."
    scp /tmp/${image_name}-${image_tag}.tar "$server:$REMOTE_APP_PATH/"
    check_status "Docker образ успешно скопирован на сервер" "Ошибка при копировании Docker образа на сервер"

    # Копируем docker-compose.yml
    scp /tmp/docker-compose.prod.yml "$server:$REMOTE_APP_PATH/docker-compose.yml"
    check_status "docker-compose.yml успешно настроен и скопирован" "Ошибка при копировании docker-compose.yml"

    # Копируем docker-entrypoint.sh
    if [ -f "docker-entrypoint.sh" ]; then
        scp docker-entrypoint.sh "$server:$REMOTE_APP_PATH/"
        check_status "docker-entrypoint.sh успешно скопирован" "Ошибка при копировании docker-entrypoint.sh"
    else
        warn "Файл docker-entrypoint.sh не найден локально. Убедитесь, что он существует на сервере."
    fi

    # Копируем статические файлы на сервер
    info "Копирование статических файлов на сервер..."

    # Проверяем наличие директории static
    if [ ! -d "static" ]; then
        warn "Директория static не существует локально. Статические файлы не будут копироваться."
    else
        # Создаем временный архив со статическими файлами
        info "Создаем архив статических файлов..."
        tar -czf /tmp/static.tar.gz -C static .
        check_status "Архив статических файлов создан" "Ошибка при создании архива статических файлов"
        
        # Отправляем архив на сервер
        info "Отправляем архив статических файлов на сервер..."
        scp /tmp/static.tar.gz "$server:$REMOTE_APP_PATH/static.tar.gz"
        check_status "Архив статических файлов отправлен на сервер" "Ошибка при отправке архива статических файлов"
        
        # Распаковываем архив на сервере
        info "Распаковываем архив статических файлов на сервере..."
        ssh "$server" "cd \"$REMOTE_APP_PATH\" && tar -xzf static.tar.gz -C static && rm static.tar.gz"
        # Устанавливаем права доступа для распакованных файлов
        ssh "$server" "sudo chown -R \$(whoami):\$(whoami) \"$REMOTE_APP_PATH/static\""
        ssh "$server" "sudo chmod -R 755 \"$REMOTE_APP_PATH/static\""
        check_status "Архив статических файлов распакован на сервере" "Ошибка при распаковке архива статических файлов"
        
        # Удаляем временный архив
        rm /tmp/static.tar.gz
        
        success "Статические файлы успешно скопированы на сервер"
    fi

    # Загрузка образа на сервере
    info "Загрузка Docker образа на сервере..."
    ssh "$server" "cd $REMOTE_APP_PATH && docker load -i ${image_name}-${image_tag}.tar"
    check_status "Docker образ успешно загружен на сервере" "Ошибка при загрузке Docker образа на сервере"
    
    # Удаление tar-архива на сервере для экономии места
    ssh "$server" "rm $REMOTE_APP_PATH/${image_name}-${image_tag}.tar"
    
    # Запуск приложения на сервере
    info "Запуск приложения на сервере с новыми настройками таймаутов..."
    info "Новые настройки: timeout=300s, graceful-timeout=300s"
    ssh "$server" "cd $REMOTE_APP_PATH && docker-compose down 2>/dev/null || true"
    ssh "$server" "cd $REMOTE_APP_PATH && docker-compose up -d --force-recreate"
    check_status "Приложение успешно запущено на сервере" "Ошибка при запуске приложения на сервере"
    
    # Запуск collectstatic для сборки статических файлов
    info "Запуск collectstatic для сборки статических файлов..."
    ssh "$server" "cd $REMOTE_APP_PATH && docker-compose exec -T web python manage.py collectstatic --noinput"
    check_status "Статические файлы успешно собраны" "Ошибка при сборке статических файлов"
    
    # После collectstatic добавляем проверку наличия CSS файлов
    info "Проверка наличия необходимых статических файлов..."
    css_files_count=$(ssh "$server" "cd $REMOTE_APP_PATH && find static/css -type f -name '*.css' | wc -l")
    if [ "$css_files_count" -eq 0 ]; then
        warn "В директории static/css не найдено CSS файлов. Возможно, статические файлы не были скопированы или собраны корректно."
        warn "Проверьте, что ваш Dockerfile включает сборку статических файлов или скопируйте их вручную на сервер."
    else
        success "Найдено $css_files_count CSS файлов в директории static/css"
    fi

    # Проверим наличие конкретных CSS файлов, которые отсутствовали в логах
    for css_file in "common.css" "landing.css" "telegram-support.css"; do
        if ssh "$server" "cd $REMOTE_APP_PATH && [ -f static/css/$css_file ]"; then
            success "Файл static/css/$css_file найден"
        else
            warn "Файл static/css/$css_file не найден! Это может вызвать проблемы при загрузке сайта."
        fi
    done
    
    # Проверка работоспособности с увеличенным временем ожидания
    info "Ожидание полного запуска приложения на сервере..."
    sleep 20
    
    # Вывод информации о контейнерах
    info "Проверка работоспособности приложения на сервере..."
    ssh "$server" "cd $REMOTE_APP_PATH && docker-compose ps"
    
    # Улучшенная проверка воркера на сервере
    info "Проверка работы воркера транскрипций на сервере..."
    worker_log=$(ssh "$server" "cd $REMOTE_APP_PATH && docker-compose logs web | grep -E 'Воркер транскрипций запущен с PID: [0-9]+' | wc -l")
    
    if [ "$worker_log" -gt 0 ]; then
        success "Воркер транскрипций на сервере запущен и работает"
    else
        warn "Воркер транскрипций на сервере может не работать. Проверьте логи."
    fi
    
    # Создание суперпользователя на сервере, если это первичный деплой
    if [ "$INIT_SUPERUSER" = true ]; then
        create_superuser "$server"
    fi
    
    # Удаление временных файлов
    rm /tmp/docker-compose.prod.yml
    rm /tmp/${image_name}-${image_tag}.tar
    
    success "Удаленный деплой на сервер $server успешно завершен!"
    info "Приложение доступно по адресу http://$server"
}

# Функция для остановки локальных контейнеров
cleanup_local() {
    info "Останавливаем локальные контейнеры..."
    docker-compose down
    success "Локальные контейнеры остановлены"
}

# Проверка аргументов командной строки
if [ $# -eq 0 ]; then
    show_help
    exit 0
fi

while [[ $# -gt 0 ]]; do
    key="$1"
    case $key in
        -l|--local)
            local_only=true
            shift
            ;;
        -d|--deploy)
            deploy=true
            server="$2"
            shift
            shift
            ;;
        -i|--init)
            INIT_SUPERUSER=true
            shift
            ;;
        -p|--app-path)
            REMOTE_APP_PATH="$2"
            shift
            shift
            ;;
        -e|--env-only)
            ENV_ONLY=true
            server="$2"
            shift
            shift
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            error "Неизвестный параметр: $key"
            show_help
            exit 1
            ;;
    esac
done

# Запуск функций в зависимости от аргументов
if [ "$ENV_ONLY" = true ]; then
    copy_env_from_server "$server"
    exit 0
fi

if [ "$local_only" = true ]; then
    local_deployment
    exit 0
fi

if [ "$deploy" = true ]; then
    # Сначала проверяем локально с параметром, указывающим, что это часть деплоя
    local_deployment "deploy"
    
    # Затем делаем удаленный деплой
    remote_deployment "$server"
    
    # После успешного деплоя останавливаем локальные контейнеры
    cleanup_local
    
    exit 0
fi 