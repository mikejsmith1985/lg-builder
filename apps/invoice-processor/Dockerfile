# Dockerfile for the invoice line-item calculation API.
# Runs on port 8001 so it can co-exist with the admin-api (port 8000).

FROM python:3.13-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd -m -u 1002 appuser && chown -R appuser:appuser /app
USER appuser

ENV INVOICE_API_KEY=dev-key-change-in-production
ENV APPLICATIONINSIGHTS_CONNECTION_STRING=

EXPOSE 8001

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
