# ---- 前端建置階段：Vue 3 後台（frontend/）----
FROM node:24-alpine AS frontend-build
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund --ignore-scripts
COPY frontend/ ./
# vite outDir 為 ../static/admin，建置後產物在 /build/static/admin
RUN npm run build

# ---- 後端執行階段 ----
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN useradd --create-home --uid 10001 appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser static ./static
# 以前端建置產物覆蓋 static/admin（版控內產物僅作備援，映像以此為準）
COPY --from=frontend-build --chown=appuser:appuser /build/static/admin ./static/admin
COPY --chown=appuser:appuser scripts ./scripts
COPY --chown=appuser:appuser eval ./eval
COPY --chown=appuser:appuser samples ./samples
RUN chmod -R a+rX /app

USER appuser

EXPOSE 8000 8001
# 預設跑主服務；predictor 服務在 docker-compose 以 command 覆寫 entrypoint
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
