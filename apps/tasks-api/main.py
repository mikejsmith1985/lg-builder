# Tasks REST API — FastAPI service with health endpoint and App Insights telemetry.
# This is the foundational scaffold; subsequent tickets add task CRUD endpoints.

import os
import uvicorn
from fastapi import FastAPI

from telemetry import initialise_app_insights

# Wire App Insights before the app handles any requests so every route is instrumented.
# Telemetry is a no-op when APPLICATIONINSIGHTS_CONNECTION_STRING is absent so the
# service starts cleanly in local environments without any cloud configuration.
initialise_app_insights()

app = FastAPI(title="Tasks API", version="1.0.0")

# In-memory task store shared by all CRUD endpoints added in later tickets.
# A module-level list is intentional — the service has no database requirement
# and scale-to-zero restarts are acceptable for this demo.
_tasks: list[dict] = []
_next_task_id: int = 1


@app.get("/health")
def health_check() -> dict[str, str]:
    """Return a simple liveness signal so ACA health probes and monitoring can confirm the service is up."""
    return {"status": "ok"}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
