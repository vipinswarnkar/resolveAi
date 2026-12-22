# syntax=docker/dockerfile:1
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Optional local OCR engine (OCR_PROVIDER=tesseract). Adds ~100 MB, so it is opt-in:
#   docker build --build-arg INSTALL_TESSERACT=true --build-arg TESSERACT_LANGS="eng hin" backend
ARG INSTALL_TESSERACT=false
ARG TESSERACT_LANGS="eng"
RUN if [ "$INSTALL_TESSERACT" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
        $(for l in $TESSERACT_LANGS; do echo "tesseract-ocr-$l"; done | grep -v 'tesseract-ocr-eng$' || true) \
      && rm -rf /var/lib/apt/lists/*; \
    fi

# requirements.lock pins every transitive dependency (requirements.txt holds only the lower bounds we ask for).
COPY requirements.lock .
RUN pip install -r requirements.lock

COPY . .
# Unprivileged user; /data holds uploads (and the SQLite checkpoint file if that backend is chosen).
RUN useradd --create-home --uid 10001 app && mkdir -p /data/storage && chown -R app:app /data /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD python -c "import sys,urllib.request as u; sys.exit(0 if u.urlopen('http://127.0.0.1:8000/health/ready', timeout=4).status == 200 else 1)"

# `exec` so uvicorn is PID 1's child and receives SIGTERM directly (graceful shutdown).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
