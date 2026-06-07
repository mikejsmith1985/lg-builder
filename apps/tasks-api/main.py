# Tasks REST API — FastAPI service with task CRUD endpoints and App Insights telemetry.

import os
import uvicorn
from datetime import datetime, timezone
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from telemetry import initialise_app_insights

initialise_app_insights()

app = FastAPI(title="Tasks API", version="1.0.0")

# In-memory task store — no database is needed for this demo.
# Each task is a dict matching the TaskResponse schema below.
_tasks: list[dict] = []
_next_task_id: int = 1


# ── Request / response models ─────────────────────────────────────────────────


class TaskCreateRequest(BaseModel):
    """Body for POST /tasks."""
    title: str
    description: str = ""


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
def list_tasks() -> list[dict]:
    """Return all tasks in insertion order."""
    return _tasks


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
