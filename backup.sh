#!/bin/bash

# Backup script for water-app
# Backups go to backups/daily in the project folder. Set BACKUP_DIR to change it.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$SCRIPT_DIR/backups/daily}"
DATE=$(date +"%Y%m%d_%H%M%S")
BACKUP_FILE="${BACKUP_DIR}/water_backup_${DATE}.sql"

# Create backup directory
mkdir -p ${BACKUP_DIR}

echo "⏰ $(date): Starting backup..."

# Backup database
docker compose exec backend sqlite3 /app/data/water.db .dump > ${BACKUP_FILE}

# Compress backup
gzip ${BACKUP_FILE}

# Keep only last 30 backups
ls -t ${BACKUP_DIR}/*.sql.gz | tail -n +31 | xargs rm -f 2>/dev/null

echo "✅ $(date): Backup complete: ${BACKUP_FILE}.gz"
echo "📊 Backup size: $(du -h ${BACKUP_FILE}.gz | cut -f1)"
echo "📁 Backups kept: $(ls ${BACKUP_DIR}/*.sql.gz 2>/dev/null | wc -l)"
