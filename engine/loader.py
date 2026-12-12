"""Reading and writing the simulation's input and output files."""

import csv
import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from .models import SimRequest, SimServer


def parse_servers(data: dict) -> list[SimServer]:
    if int(data.get("tick_seconds", 1)) != 1:
        raise ValueError("Only tick_seconds = 1 is supported")

    servers: list[SimServer] = []
    seen = set()
    for raw in data.get("servers", []):
        server = SimServer(
            id=str(raw["id"]).strip(),
            cpu_units_per_tick=int(raw["cpu_units_per_tick"]),
            mem_mb=int(raw["mem_mb"]),
            rate_limit_per_sec=int(raw["rate_limit_per_sec"]),
        )
        validate_server(server)
        if server.id in seen:
            raise ValueError(f"Duplicate server id: {server.id}")
        seen.add(server.id)
        servers.append(server)
    return servers


def validate_server(server: SimServer) -> None:
    if not server.id:
        raise ValueError("SimServer id must not be empty")
    for field in ("cpu_units_per_tick", "mem_mb"):
        if getattr(server, field) <= 0:
            raise ValueError(f"SimServer '{server.id}': {field} must be > 0")
    # 0 is allowed: the server is draining and accepts no new requests
    if server.rate_limit_per_sec < 0:
        raise ValueError(f"SimServer '{server.id}': rate_limit_per_sec must be >= 0")


def load_servers(path: Path) -> list[SimServer]:
    return parse_servers(json.loads(Path(path).read_text(encoding="utf-8")))


def save_servers(path: Path, servers: Iterable[SimServer]) -> None:
    data = {
        "tick_seconds": 1,
        "servers": [
            {
                "id": s.id,
                "cpu_units_per_tick": s.cpu_units_per_tick,
                "mem_mb": s.mem_mb,
                "rate_limit_per_sec": s.rate_limit_per_sec,
            }
            for s in servers
        ],
    }
    _atomic_write(Path(path), json.dumps(data, indent=2) + "\n")


def load_requests(path: Path) -> list[SimRequest]:
    requests: list[SimRequest] = []
    seen = set()
    with Path(path).open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required = {"t", "request_id", "work_units", "mem_mb"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"requests.csv must contain columns: {sorted(required)}")
        for seq, row in enumerate(reader):
            request = SimRequest(
                id=row["request_id"].strip(),
                arrival_t=int(row["t"]),
                work_units=int(row["work_units"]),
                mem_mb=int(row["mem_mb"]),
                seq=seq,
            )
            if not request.id:
                raise ValueError(f"Row {seq + 2}: request_id must not be empty")
            if request.id in seen:
                raise ValueError(f"Duplicate request_id: {request.id}")
            if request.arrival_t < 0:
                raise ValueError(f"SimRequest '{request.id}': t must be >= 0")
            seen.add(request.id)
            requests.append(request)
    return requests


def write_run_jsonl(path: Path, events: Iterable[dict]) -> None:
    """Write events as JSON Lines. Overwrites the file atomically."""
    lines = (json.dumps(e, separators=(",", ":")) for e in events)
    _atomic_write(Path(path), "\n".join(lines) + "\n")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp file in the same folder, so os.replace is an atomic rename.
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
