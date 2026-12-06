# ==========================================
# ETAPA 1: COMPILACION DEL FRONTEND
# ==========================================
FROM node:22-alpine AS frontend
WORKDIR /frontend
COPY package*.json ./
RUN npm install
COPY theme ./theme
COPY templates ./templates
COPY apps ./apps
RUN npm run build

# ==========================================
# ETAPA 2: APLICACION DJANGO
# ==========================================
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Copiar los recursos frontend compilados
COPY --from=frontend /frontend/theme/static/theme/ /app/theme/static/theme/

# Copiar y dar permisos al script de entrada (entrypoint)
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

# Directorio para archivos estáticos recopilados
RUN mkdir -p /app/staticfiles \
    && useradd --create-home appuser \
    && chown -R appuser:appuser /app

USER appuser
EXPOSE 8000
CMD ["/app/entrypoint.sh"]
