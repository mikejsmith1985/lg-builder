# Tests for the Tasks API: scaffold (T1), create+list (T2), get/update/delete (T3), filters (T4), stats (T5).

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


# ── T4: query filters (status, limit, offset) ─────────────────────────────────


def _setup_mixed_tasks():
    """Create 3 open + 2 completed tasks; return their response dicts."""
    tasks = []
    for i in range(1, 4):
        tasks.append(_create(f"Open {i}"))
    for i in range(1, 3):
        r = _create(f"Done {i}")
        client.put(f"/tasks/{r['id']}", json={"status": "completed"})
        tasks.append(r)
    return tasks


def test_filter_by_status_open_returns_only_open_tasks():
    _setup_mixed_tasks()
    response = client.get("/tasks?status=open")
    assert response.status_code == 200
    statuses = [t["status"] for t in response.json()]
    assert all(s == "open" for s in statuses)
    assert len(statuses) == 3


def test_filter_by_status_completed_returns_only_completed_tasks():
    _setup_mixed_tasks()
    response = client.get("/tasks?status=completed")
    assert response.status_code == 200
    statuses = [t["status"] for t in response.json()]
    assert all(s == "completed" for s in statuses)
    assert len(statuses) == 2


def test_filter_by_invalid_status_returns_422():
    response = client.get("/tasks?status=unknown")
    assert response.status_code == 422


def test_limit_caps_number_of_results():
    _setup_mixed_tasks()
    response = client.get("/tasks?limit=2")
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_offset_skips_leading_tasks():
    _setup_mixed_tasks()
    all_tasks = client.get("/tasks").json()
    response = client.get("/tasks?offset=2")
    assert response.status_code == 200
    assert response.json() == all_tasks[2:]


def test_limit_and_offset_together():
    _setup_mixed_tasks()
    all_tasks = client.get("/tasks").json()
    response = client.get("/tasks?offset=1&limit=2")
    assert response.status_code == 200
    assert response.json() == all_tasks[1:3]


def test_status_filter_combined_with_limit():
    _setup_mixed_tasks()
    response = client.get("/tasks?status=open&limit=1")
    assert response.status_code == 200
    result = response.json()
    assert len(result) == 1
    assert result[0]["status"] == "open"


def test_offset_beyond_end_returns_empty():
    _setup_mixed_tasks()
    response = client.get("/tasks?offset=100")
    assert response.status_code == 200
    assert response.json() == []


# ── T5: task stats — seeded defect ────────────────────────────────────────────


def test_stats_returns_200_with_no_tasks():
    response = client.get("/tasks/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 0
    assert body["avg_completion_seconds"] == 0.0


def test_stats_counts_only_completed_tasks_correctly():
    """With only completed tasks the endpoint works and reports correct counts."""
    r = _create("Done task")
    client.put(f"/tasks/{r['id']}", json={"status": "completed"})
    response = client.get("/tasks/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body.get("completed") == 1
    assert body["avg_completion_seconds"] >= 0


def test_stats_500_when_open_tasks_present():
    """DEFECT: the endpoint crashes with 500 when any task has completed_at=None (open task)."""
    r = _create("Open task")
    client.put(f"/tasks/{r['id']}", json={"status": "completed"})
    _create("Still open task")  # open task — completed_at is None
    # raise_server_exceptions=False makes the client return a 500 response instead of re-raising.
    lenient_client = TestClient(app, raise_server_exceptions=False)
    response = lenient_client.get("/tasks/stats")
    # The bug: fromisoformat(None) raises TypeError → FastAPI returns 500
    assert response.status_code == 500
