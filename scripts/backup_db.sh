#!/bin/bash

# Configuración de respaldo para Sistema de Control Electoral (MPH)
PROJECT_DIR="/home/roosivelt/docker/EFSRT/mph"
BACKUP_DIR="$PROJECT_DIR/backups"
CONTAINER_NAME="electoral_db"
DB_NAME="${DB_NAME:-control_electoral}"
DB_USER="${DB_USER:-electoral_user}"
DATE=$(date +"%Y%m%d_%H%M%S")
FILENAME="$BACKUP_DIR/backup_${DB_NAME}_${DATE}.sql.gz"
RETENTION_DAYS=7

# Configuración Cloudflare R2 (opcional, si se configuran las variables)
R2_BUCKET="${R2_BUCKET:-}"
R2_ENDPOINT="${R2_ENDPOINT:-}"

mkdir -p "$BACKUP_DIR"

echo "[$(date)] Iniciando respaldo de la base de datos PostgreSQL ($DB_NAME)..."

# Verificar si el contenedor está corriendo
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
    docker exec -t "$CONTAINER_NAME" pg_dump -U "$DB_USER" "$DB_NAME" | gzip > "$FILENAME"
else
    echo "[$(date)] ADVERTENCIA: Contenedor $CONTAINER_NAME no encontrado o inactivo. Intentando respaldo local..." >&2
    pg_dump -U "$DB_USER" -h localhost "$DB_NAME" | gzip > "$FILENAME"
fi

if [ $? -eq 0 ] && [ -s "$FILENAME" ]; then
    echo "[$(date)] ¡Respaldo local completado con éxito: $FILENAME!"

    # Subir a Cloudflare R2 si está configurado
    if [ -n "$R2_BUCKET" ] && [ -n "$R2_ENDPOINT" ] && command -v aws &> /dev/null; then
        echo "[$(date)] Subiendo respaldo a Cloudflare R2 ($R2_BUCKET)..."
        aws s3 cp "$FILENAME" "s3://$R2_BUCKET/backups/" --endpoint-url "$R2_ENDPOINT"
        if [ $? -eq 0 ]; then
            echo "[$(date)] ¡Respaldo subido exitosamente a Cloudflare R2!"
        else
            echo "[$(date)] ADVERTENCIA: Falló la subida a Cloudflare R2, pero el respaldo local está seguro." >&2
        fi
    fi
else
    echo "[$(date)] ERROR: Falló la creación del respaldo o el archivo está vacío." >&2
    exit 1
fi

# Limpieza de respaldos antiguos locales
find "$BACKUP_DIR" -name "backup_*.sql.gz" -mtime +$RETENTION_DAYS -exec rm {} \;
echo "[$(date)] Limpieza local completada (se conservan los últimos $RETENTION_DAYS días)."
