FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    BROWSER_HEADLESS=true \
    BROWSER_CHANNEL="" \
    APP_ENV=production \
    DATA_DIR=/data \
    PORT=8000
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && useradd --create-home --uid 10001 tester \
    && mkdir /data \
    && chown tester:tester /data
COPY --chown=tester:tester tester ./tester
COPY --chown=tester:tester target_app ./target_app
COPY --chown=tester:tester scripts/start_server.py ./scripts/start_server.py
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/health', timeout=4)"
CMD ["python", "scripts/start_server.py"]
