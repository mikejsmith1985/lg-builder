# Tests for the Tasks API scaffold (T1): health endpoint and App Insights init.

import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_returns_200_with_ok_status():
    """GET /health must respond 200 with {"status": "ok"} so ACA probes pass."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_content_type_is_json():
    response = client.get("/health")
    assert "application/json" in response.headers["content-type"]
