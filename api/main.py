"""FastAPI backend for the load balancer simulation.

Run locally:
  python -m uvicorn api.main:app --reload
Interactive docs: http://127.0.0.1:8000/docs
"""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Load Balancer Simulation API")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health")
def health() -> HealthResponse:
    """Liveness check: the API process is up and answering requests."""
    return HealthResponse(status="ok")
