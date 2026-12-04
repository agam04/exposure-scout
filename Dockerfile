# CAPMAP:DEPLOY:start
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=8080
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY scout ./scout
COPY migrations ./migrations
COPY scripts ./scripts

ARG GIT_SHA=dev
ENV GIT_SHA=${GIT_SHA}

# Non-root at runtime.
RUN useradd --uid 10001 --no-create-home scout
USER scout

CMD ["sh", "-c", "exec uvicorn scout.web.app:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
# CAPMAP:DEPLOY:end
