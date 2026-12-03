FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY lifeos ./lifeos
RUN pip install --no-cache-dir .

RUN useradd --create-home appuser
USER appuser

# Platform supplies PORT; TLS is terminated by the platform edge.
CMD ["sh", "-c", "uvicorn lifeos.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
