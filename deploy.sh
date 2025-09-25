#!/bin/bash

# Скрипт развертывания Betting API
set -e

# Переменные
DOMAIN="your-domain.com"
EMAIL="your-email@example.com"
APP_DIR="/opt/betting-api"
REPO_URL="https://github.com/your-username/betting-api.git"

echo "🚀 Начинаем развертывание Betting API..."

# Обновление системы
echo "📦 Обновление системы..."
sudo apt update && sudo apt upgrade -y

# Установка необходимых пакетов
echo "📦 Установка зависимостей..."
sudo apt install -y docker.io docker-compose nginx certbot python3-certbot-nginx git ufw

# Настройка фаервола
echo "🔒 Настройка фаервола..."
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow ssh
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable

# Запуск Docker
echo "🐳 Настройка Docker..."
sudo systemctl start docker
sudo systemctl enable docker
sudo usermod -aG docker $USER

# Создание директории приложения
echo "📁 Создание директории приложения..."
sudo mkdir -p $APP_DIR
sudo chown $USER:$USER $APP_DIR

# Клонирование репозитория (если нужно)
# cd $APP_DIR
# git clone $REPO_URL .

# Создание папки для SSL сертификатов
sudo mkdir -p /var/www/certbot

# Генерация секретных ключей
SECRET_KEY=$(openssl rand -hex 32)
ADMIN_TOKEN=$(openssl rand -hex 32)

echo "🔑 Сгенерированные ключи:"
echo "SECRET_KEY=$SECRET_KEY"
echo "ADMIN_TOKEN=$ADMIN_TOKEN"
echo "Сохраните их в безопасном месте!"

# Обновление docker-compose.yml с новыми ключами
sed -i "s/your-super-secure-secret-key-change-this/$SECRET_KEY/g" docker-compose.yml
sed -i "s/your-admin-token-change-this/$ADMIN_TOKEN/g" docker-compose.yml

# Обновление nginx.conf с доменом
sed -i "s/your-domain.com/$DOMAIN/g" nginx-production.conf
cp nginx-production.conf nginx.conf

# Временный nginx для получения сертификата
echo "🌐 Настройка временного nginx..."
sudo tee /etc/nginx/sites-available/default > /dev/null <<EOL
server {
    listen 80;
    server_name $DOMAIN www.$DOMAIN;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 200 'OK';
        add_header Content-Type text/plain;
    }
}
EOL

sudo systemctl restart nginx

# Получение SSL сертификата
echo "🔐 Получение SSL сертификата..."
sudo certbot certonly \
    --webroot \
    --webroot-path=/var/www/certbot \
    --email $EMAIL \
    --agree-tos \
    --no-eff-email \
    -d $DOMAIN \
    -d www.$DOMAIN

# Остановка nginx
sudo systemctl stop nginx

# Запуск приложения
echo "🚀 Запуск приложения..."
docker-compose up -d --build

# Настройка автообновления сертификата
echo "🔄 Настройка автообновления сертификата..."
(crontab -l 2>/dev/null; echo "0 12 * * * /usr/bin/certbot renew --quiet && docker-compose restart nginx") | crontab -

# Проверка статуса
echo "✅ Проверка статуса сервисов..."
docker-compose ps

echo ""
echo "🎉 Развертывание завершено!"
echo ""
echo "API доступно по адресу: https://$DOMAIN"
echo "Документация API: https://$DOMAIN/docs"
echo ""
echo "Важные команды:"
echo "  Просмотр логов: docker-compose logs -f"
echo "  Перезапуск: docker-compose restart"
echo "  Остановка: docker-compose down"
echo "  Обновление: git pull && docker-compose up -d --build"
echo ""
echo "Admin токен: $ADMIN_TOKEN"
echo "Сохраните его в безопасном месте!"