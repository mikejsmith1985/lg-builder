# Tasks REST API — FastAPI service with task CRUD endpoints and App Insights telemetry.

import os
import uvicorn
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from telemetry import initialise_app_insights

initialise_app_insights()

app = FastAPI(title="Tasks API", version="1.0.0")

# In-memory task store — no database is needed for this demo.
# Each task is a dict matching the TaskResponse schema below.
_tasks: list[dict] = []
_next_task_id: int = 1


# ── Request / response models ─────────────────────────────────────────────────


_VALID_STATUSES = {"open", "completed"}


class TaskCreateRequest(BaseModel):
    """Body for POST /tasks."""
    title: str
    description: str = ""


class TaskUpdateRequest(BaseModel):
    """Body for PUT /tasks/{id} — all fields optional (partial update)."""
    title: str | None = None
    description: str | None = None
    status: str | None = None


class TaskResponse(BaseModel):
    """Shape returned for every task endpoint."""
    id: int
    title: str
    description: str
    status: str
    created_at: str
    completed_at: str | None


# ── Health ────────────────────────────────────────────────────────────────────


@app.get("/health")
def health_check() -> dict[str, str]:
    """Return a liveness signal so ACA health probes and monitoring confirm the service is up."""
    return {"status": "ok"}


# ── Task collection endpoints (T2) ────────────────────────────────────────────


@app.post("/tasks", response_model=TaskResponse, status_code=201)
def create_task(task_request: TaskCreateRequest) -> dict:
    """Create a new task and return it with an auto-assigned id and 'open' status."""
    global _next_task_id
    new_task = {
        "id": _next_task_id,
        "title": task_request.title,
        "description": task_request.description,
        "status": "open",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
    }
    _tasks.append(new_task)
    _next_task_id += 1
    return new_task


@app.get("/tasks", response_model=list[TaskResponse])
def list_tasks(
    status: str | None = Query(None, description="Filter by status ('open' or 'completed')"),
    limit: int | None = Query(None, ge=1, description="Maximum number of tasks to return"),
    offset: int = Query(0, ge=0, description="Number of tasks to skip before returning results"),
) -> list[dict]:
    """Return tasks with optional status filter, pagination (offset/limit)."""
    if status is not None and status not in _VALID_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {sorted(_VALID_STATUSES)}")
    result = [t for t in _tasks if status is None or t["status"] == status]
    result = result[offset:]
    if limit is not None:
        result = result[:limit]
    return result


# ── Task stats endpoint (T5) ─────────────────────────────────────────────────
# NOTE: this route MUST be defined before GET /tasks/{task_id} so the literal
# path segment "stats" is not swallowed by the integer parameter matcher.


@app.get("/tasks/stats")
def get_task_stats() -> dict:
    """Return per-status counts and average completion time across all tasks."""
    counts: dict[str, int] = {}
    for task in _tasks:
        counts[task["status"]] = counts.get(task["status"], 0) + 1

    # BUG: iterates over ALL tasks — open tasks have completed_at=None which causes
    # TypeError when passed to datetime.fromisoformat(), producing a 500 on any
    # store that contains at least one open task. Fix = filter to completed only.
    completion_times = []
    for task in _tasks:
        created = datetime.fromisoformat(task["created_at"])
        completed = datetime.fromisoformat(task["completed_at"])  # crashes when None
        completion_times.append((completed - created).total_seconds())

    avg = sum(completion_times) / len(completion_times) if completion_times else 0.0
    return {
        "total": len(_tasks),
        **counts,
        "avg_completion_seconds": avg,
    }


# ── Task item endpoints (T3) ──────────────────────────────────────────────────


def _find_task(task_id: int) -> dict:
    """Return the task dict for task_id, or raise 404."""
    for task in _tasks:
        if task["id"] == task_id:
            return task
    raise HTTPException(status_code=404, detail=f"Task {task_id} not found")


@app.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task(task_id: int) -> dict:
    """Return a single task by id, or 404 if it does not exist."""
    return _find_task(task_id)


@app.put("/tasks/{task_id}", response_model=TaskResponse)
def update_task(task_id: int, update: TaskUpdateRequest) -> dict:
    """Partially update a task. Setting status='completed' stamps completed_at; 'open' clears it."""
    task = _find_task(task_id)
    if update.status is not None and update.status not in _VALID_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {sorted(_VALID_STATUSES)}")
    if update.title is not None:
        task["title"] = update.title
    if update.description is not None:
        task["description"] = update.description
    if update.status is not None:
        task["status"] = update.status
        if update.status == "completed":
            task["completed_at"] = datetime.now(timezone.utc).isoformat()
        elif update.status == "open":
            task["completed_at"] = None
    return task


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int) -> None:
    """Delete a task by id. Returns 204 on success, 404 if not found."""
    task = _find_task(task_id)
    _tasks.remove(task)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
