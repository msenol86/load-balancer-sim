# Backend: FastAPI + the simulation engine.
FROM python:3.14-slim

# No .pyc files in the image, and logs appear immediately in `docker compose logs`
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install the dependencies first: this layer is cached as long as requirements.txt does not change
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY engine/ engine/
COPY api/ api/
COPY tools/ tools/
# Default data, so the image also works on its own. docker-compose.yml mounts ./data and ./output over these.
COPY data/ data/

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
