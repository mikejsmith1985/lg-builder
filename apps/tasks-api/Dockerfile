# Tasks API — single-container image for Azure Container Apps.
# Runs the FastAPI service on port 8080 via uvicorn.

FROM python:3.11-slim

WORKDIR /app

# Install dependencies first so this layer is cached across code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source.
COPY *.py ./

# ACA health probes and the SDLC pipeline watcher expect the service on 8080.
EXPOSE 8080

CMD ["python", "main.py"]
