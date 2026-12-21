FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN useradd --create-home --uid 10003 gridtrap

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . && rm -rf /app/src

USER gridtrap
EXPOSE 8000
# Dois workers para que o fan-out via Redis Pub/Sub seja exercitado desde o ambiente local.
# --ws-max-size baixo: o feed é só de saída, o cliente não tem o que enviar.
CMD ["uvicorn", "--factory", "gridtrap_api.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "2", \
     "--ws-max-size", "4096", "--no-server-header", "--no-access-log"]
