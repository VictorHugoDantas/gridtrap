FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GRIDTRAP_LOG_PATH=/data/events.jsonl

RUN useradd --create-home --uid 10001 gridtrap \
    && mkdir /data && chown gridtrap /data

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir ".[redis]" && rm -rf /app/src

USER gridtrap
EXPOSE 5020 2404 20000
CMD ["gridtrap-sensor"]
