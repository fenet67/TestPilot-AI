# TestPilot AI backend image: the API and the Celery worker share it (Day 20).
# Chromium and its system libraries are baked in so a container needs no network
# access to run a browser.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# Dependencies first so the layer survives source edits.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium

COPY . .

# Run as a non-root user. The browser lives in a shared path the user can read.
RUN useradd --create-home --shell /bin/bash app \
    && chown -R app:app /app /ms-playwright
USER app

EXPOSE 8000
ENTRYPOINT ["sh", "docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
