# Tests for the Tasks API: scaffold (T1), create+list (T2), get/update/delete (T3).

import pytest
from fastapi.testclient import TestClient
import main  # imported so we can reset shared state between tests
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_task_store():
    """Clear the in-memory task list and reset the id counter before each test."""
    main._tasks.clear()
    main._next_task_id = 1


# ── T1: health ────────────────────────────────────────────────────────────────


def test_health_returns_200_with_ok_status():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_content_type_is_json():
    response = client.get("/health")
    assert "application/json" in response.headers["content-type"]


# ── T2: create + list tasks ───────────────────────────────────────────────────


def test_create_task_returns_201_with_task_fields():
    response = client.post("/tasks", json={"title": "Write tests", "description": "TDD"})
    assert response.status_code == 201
    body = response.json()
    assert body["id"] == 1
    assert body["title"] == "Write tests"
    assert body["description"] == "TDD"
    assert body["status"] == "open"
    assert body["completed_at"] is None
    assert "created_at" in body


def test_create_task_description_defaults_to_empty_string():
    response = client.post("/tasks", json={"title": "Minimal task"})
    assert response.status_code == 201
    assert response.json()["description"] == ""


def test_create_task_missing_title_returns_422():
    response = client.post("/tasks", json={"description": "no title"})
    assert response.status_code == 422


def test_create_task_auto_increments_id():
    client.post("/tasks", json={"title": "First"})
    response = client.post("/tasks", json={"title": "Second"})
    assert response.json()["id"] == 2


def test_list_tasks_returns_empty_list_when_no_tasks():
    response = client.get("/tasks")
    assert response.status_code == 200
    assert response.json() == []


def test_list_tasks_returns_all_created_tasks_in_order():
    client.post("/tasks", json={"title": "Alpha"})
    client.post("/tasks", json={"title": "Beta"})
    response = client.get("/tasks")
    titles = [t["title"] for t in response.json()]
    assert titles == ["Alpha", "Beta"]


# ── T3: get / update / delete by id ──────────────────────────────────────────


def _create(title: str, description: str = "") -> dict:
    return client.post("/tasks", json={"title": title, "description": description}).json()


def test_get_task_returns_task():
    task = _create("My task")
    response = client.get(f"/tasks/{task['id']}")
    assert response.status_code == 200
    assert response.json()["title"] == "My task"


def test_get_task_returns_404_for_unknown_id():
    response = client.get("/tasks/999")
    assert response.status_code == 404


def test_update_task_title():
    task = _create("Old title")
    response = client.put(f"/tasks/{task['id']}", json={"title": "New title"})
    assert response.status_code == 200
    assert response.json()["title"] == "New title"
    assert response.json()["description"] == task["description"]  # unchanged


def test_update_task_status_to_completed_stamps_completed_at():
    task = _create("Finish me")
    response = client.put(f"/tasks/{task['id']}", json={"status": "completed"})
    body = response.json()
    assert body["status"] == "completed"
    assert body["completed_at"] is not None


def test_update_task_status_back_to_open_clears_completed_at():
    task = _create("Finish me")
    client.put(f"/tasks/{task['id']}", json={"status": "completed"})
    response = client.put(f"/tasks/{task['id']}", json={"status": "open"})
    body = response.json()
    assert body["status"] == "open"
    assert body["completed_at"] is None


def test_update_task_invalid_status_returns_422():
    task = _create("Some task")
    response = client.put(f"/tasks/{task['id']}", json={"status": "invalid_status"})
    assert response.status_code == 422


def test_update_task_returns_404_for_unknown_id():
    response = client.put("/tasks/999", json={"title": "Ghost"})
    assert response.status_code == 404


def test_delete_task_returns_204():
    task = _create("Temp task")
    response = client.delete(f"/tasks/{task['id']}")
    assert response.status_code == 204


def test_delete_task_removes_it_from_list():
    task = _create("To be deleted")
    client.delete(f"/tasks/{task['id']}")
    response = client.get("/tasks")
    assert all(t["id"] != task["id"] for t in response.json())


def test_delete_task_returns_404_for_unknown_id():
    response = client.delete("/tasks/999")
    assert response.status_code == 404
