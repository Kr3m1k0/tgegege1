#!/bin/bash

# Скрипт для резервного копирования данных

set -e

BACKUP_DIR="backups"
DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="backup_${DATE}.tar.gz"

echo "📦 Создаем резервную копию..."

# Создаем директорию для бэкапов
mkdir -p $BACKUP_DIR

# Останавливаем приложение (но не Redis для сохранения данных)
docker-compose stop app

# Создаем архив с данными
tar -czf "$BACKUP_DIR/$BACKUP_FILE" \
    --exclude='backups' \
    --exclude='.git' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    .

# Также создаем дамп Redis данных
docker-compose exec -T redis redis-cli BGSAVE
sleep 2
docker cp betting_redis:/data/dump.rdb "$BACKUP_DIR/redis_dump_${DATE}.rdb"

# Запускаем приложение обратно
docker-compose start app

# Удаляем старые бэкапы (старше 7 дней)
find $BACKUP_DIR -name "backup_*.tar.gz" -mtime +7 -delete
find $BACKUP_DIR -name "redis_dump_*.rdb" -mtime +7 -delete

echo "✅ Резервная копия создана: $BACKUP_DIR/$BACKUP_FILE"
echo "📊 Размер архива: $(du -h "$BACKUP_DIR/$BACKUP_FILE" | cut -f1)"

# Показываем список всех бэкапов
echo "📋 Доступные резервные копии:"
ls -la $BACKUP_DIR/