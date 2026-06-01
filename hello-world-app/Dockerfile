# Hello World POC Service — minimal container for Azure Container Apps.
# Serves a single /hello endpoint; INTRODUCE_BUG env var controls whether it
# returns 200 (correct) or 500 (defect) so the workflow monitoring loop can
# detect and fix the bug without touching the image.
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
# ACA ingress targets this port.
EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
