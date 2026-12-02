FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    OUTBOX_PATH=/app/data/outbox.sqlite3

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py outbox.py ./

RUN mkdir -p /app/data && useradd -m -u 10001 notifier && chown -R notifier /app/data
USER notifier

EXPOSE 8091
CMD ["gunicorn", "--bind", "0.0.0.0:8091", "--workers", "1", "--threads", "4", "app:create_app()"]
