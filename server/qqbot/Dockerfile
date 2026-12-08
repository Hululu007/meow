FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QQBOT_DOCS_ROOT=/app/site/docs \
    QQBOT_LOG=/app/logs/events.jsonl \
    QQBOT_VIEW_HOST=0.0.0.0 \
    QQBOT_VIEW_PORT=8088 \
    QQBOT_NOTIFY_STATE=/app/state/notify.json

WORKDIR /app

COPY server/qqbot/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && apt-get update \
    && apt-get install -y --no-install-recommends ripgrep ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY server/qqbot/bot.py ./bot.py
COPY server/qqbot/meowbot ./meowbot
COPY site/docs ./site/docs
COPY client/apps/web/package.json ./client/apps/web/package.json

RUN useradd --create-home --uid 10001 meow \
    && mkdir -p /app/logs /app/state \
    && chown -R meow:meow /app
USER meow

EXPOSE 8088

CMD ["python", "bot.py"]
