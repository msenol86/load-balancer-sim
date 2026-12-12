"""FastAPI backend for the load balancer simulation.

Run locally:
  python -m uvicorn api.main:app --reload
Interactive docs: http://127.0.0.1:8000/docs
"""

import os
import threading
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import BaseModel

from engine import SimServer, load_servers, save_servers

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Where the server list is stored. The SERVERS_FILE environment variable overrides it (used by Docker).
SERVERS_FILE = Path(os.environ.get("SERVERS_FILE", PROJECT_ROOT / "data" / "servers.json"))

app = FastAPI(title="Load Balancer Simulation API")

# FastAPI runs these endpoints in a thread pool, so two requests can change servers.json at the
# same time. Every read-modify-write of the file holds this lock, so no change gets lost.
servers_file_lock = threading.Lock()


def get_servers_file() -> Path:
    """Path of servers.json. A dependency, so tests can point it at a temporary file."""
    return SERVERS_FILE


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health")
def health() -> HealthResponse:
    """Liveness check: the API process is up and answering requests."""
    return HealthResponse(status="ok")


@app.get("/servers")
def list_servers(servers_file: Annotated[Path, Depends(get_servers_file)]) -> list[SimServer]:
    """All servers in servers.json, in file order."""
    return load_servers(servers_file)


@app.post("/servers", status_code=status.HTTP_201_CREATED)
def create_server(server: SimServer, servers_file: Annotated[Path, Depends(get_servers_file)]) -> SimServer:
    """Add a server. Returns 409 if a server with the same id already exists."""
    with servers_file_lock:
        servers = load_servers(servers_file)
        if any(existing.id == server.id for existing in servers):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Server '{server.id}' already exists",
            )
        save_servers(servers_file, [*servers, server])
    return server
