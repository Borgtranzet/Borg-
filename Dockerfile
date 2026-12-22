FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY static ./static
COPY templates ./templates

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /data \
    && chown app:app /data

# Demo-only SQLite storage. Render free instances do not provide durable local storage.
ENV DATABASE_URL=sqlite:////data/borg.db
EXPOSE 10000
USER app

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; p=os.getenv('PORT','10000'); urllib.request.urlopen(f'http://127.0.0.1:{p}/health', timeout=2)"

CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
