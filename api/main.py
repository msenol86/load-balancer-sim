"""FastAPI backend for the load balancer simulation.

Run locally:
  python -m uvicorn api.main:app --reload
Interactive docs: http://127.0.0.1:8000/api/docs

All routes live under /api.
"""

import os
import threading
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse

from api.schemas import HealthResponse, SimulationSummary, UpdateSimServer
from engine import (
    SimRequest,
    SimServer,
    SimulationConfig,
    load_requests,
    load_servers,
    save_servers,
    simulate,
    summarize,
    write_run_jsonl,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Where the server list is stored. The SERVERS_FILE environment variable overrides it (used by Docker).
SERVERS_FILE = Path(os.environ.get("SERVERS_FILE", PROJECT_ROOT / "data" / "servers.json"))

# The company's original server list. The API only reads it: POST /api/servers/reset copies it into SERVERS_FILE.
DEFAULT_SERVERS_FILE = PROJECT_ROOT / "data" / "servers-default.json"

# Simulation input and output. Environment variables override them (used by Docker).
REQUESTS_FILE = Path(os.environ.get("REQUESTS_FILE", PROJECT_ROOT / "data" / "requests.csv"))
RUN_FILE = Path(os.environ.get("RUN_FILE", PROJECT_ROOT / "output" / "run.jsonl"))

# Docs under /api too, so they are reachable through the same proxy as the routes
app = FastAPI(title="Load Balancer Simulation API", docs_url="/api/docs", openapi_url="/api/openapi.json")
router = APIRouter(prefix="/api")

# FastAPI runs these endpoints in a thread pool, so two requests can change servers.json at the
# same time. Every read-modify-write of the file holds this lock, so no change gets lost.
servers_file_lock = threading.Lock()


def get_servers_file() -> Path:
    """Path of servers.json. A dependency, so tests can point it at a temporary file."""
    return SERVERS_FILE


def get_requests_file() -> Path:
    """Path of requests.csv. A dependency, so tests can point it at a temporary file."""
    return REQUESTS_FILE


def get_run_file() -> Path:
    """Where run.jsonl is written. A dependency, so tests can point it at a temporary file."""
    return RUN_FILE


@router.get("/health")
def health() -> HealthResponse:
    """Liveness check: the API process is up and answering requests."""
    return HealthResponse(status="ok")


@router.get("/servers")
def list_servers(servers_file: Annotated[Path, Depends(get_servers_file)]) -> list[SimServer]:
    """All servers in servers.json, in file order."""
    return load_servers(servers_file)


@router.post("/servers", status_code=status.HTTP_201_CREATED)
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


@router.put("/servers/{server_id}")
def update_server(
    server_id: str, settings: UpdateSimServer, servers_file: Annotated[Path, Depends(get_servers_file)]
) -> SimServer:
    """Replace a server's settings. The id comes from the URL and cannot change."""
    server = SimServer(id=server_id, **settings.model_dump())
    with servers_file_lock:
        servers = load_servers(servers_file)
        if not any(existing.id == server_id for existing in servers):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Server '{server_id}' not found",
            )
        # Keep the server at the same position in the list
        updated_servers = [server if existing.id == server_id else existing for existing in servers]
        save_servers(servers_file, updated_servers)
    return server


@router.delete("/servers/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_server(server_id: str, servers_file: Annotated[Path, Depends(get_servers_file)]) -> None:
    """Remove a server. Returns 404 if it does not exist."""
    with servers_file_lock:
        servers = load_servers(servers_file)
        if not any(existing.id == server_id for existing in servers):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Server '{server_id}' not found",
            )
        remaining_servers = [existing for existing in servers if existing.id != server_id]
        save_servers(servers_file, remaining_servers)


@router.post("/servers/reset")
def reset_servers(servers_file: Annotated[Path, Depends(get_servers_file)]) -> list[SimServer]:
    """Overwrite servers.json with the default servers from servers-default.json."""
    with servers_file_lock:
        default_servers = load_servers(DEFAULT_SERVERS_FILE)
        save_servers(servers_file, default_servers)
    return default_servers


@router.get("/requests")
def list_requests(requests_file: Annotated[Path, Depends(get_requests_file)]) -> list[SimRequest]:
    """All requests in requests.csv, in file order. Read only: the API never changes this file."""
    return load_requests(requests_file)


@router.post("/simulations")
def run_simulation(
    servers_file: Annotated[Path, Depends(get_servers_file)],
    requests_file: Annotated[Path, Depends(get_requests_file)],
    run_file: Annotated[Path, Depends(get_run_file)],
    config: SimulationConfig = SimulationConfig(),
) -> SimulationSummary:
    """Run the simulation with the current servers and requests.csv, write run.jsonl and return a summary.

    The body is optional: without one, the default config is used. Running again with the same
    servers, requests and config overwrites run.jsonl with identical content.
    """
    with servers_file_lock:
        servers = load_servers(servers_file)
    if not servers:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No servers configured: add a server or reset the servers first",
        )
    requests = load_requests(requests_file)
    events = simulate(servers, requests, config)
    write_run_jsonl(run_file, events)
    return SimulationSummary(**summarize(requests, events))


@router.get("/simulations/latest", response_class=FileResponse)
def get_latest_run(run_file: Annotated[Path, Depends(get_run_file)]) -> FileResponse:
    """The run.jsonl of the latest simulation, as a file (one JSON event per line)."""
    if not run_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No simulation has been run yet: call POST /api/simulations first",
        )
    return FileResponse(run_file, media_type="application/x-ndjson", filename="run.jsonl")


app.include_router(router)
