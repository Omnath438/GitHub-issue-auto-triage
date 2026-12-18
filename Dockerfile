# PART: container image. Build once, run anywhere (Render, Fly.io, Railway, your own server).
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
# train the model now so the first visit is instant
RUN python -c "from triage import model; model.train()" \
 && useradd -m app && mkdir -p /app/instance && chown -R app /app
USER app
EXPOSE 8000
# One process with many threads: the background sync and rate limits live in memory.
CMD ["sh", "-c", "gunicorn wsgi:app --bind 0.0.0.0:${PORT:-8000} --workers 1 --threads 8 --timeout 120"]
