"""Reading and writing the simulation's input and output files."""

import csv
import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from pydantic import ValidationError

from .models import SimRequest, SimServer


def parse_servers(data: dict) -> list[SimServer]:
    if int(data.get("tick_seconds", 1)) != 1:
        raise ValueError("Only tick_seconds = 1 is supported")

    servers: list[SimServer] = []
    seen = set()
    for raw in data.get("servers", []):
        server = SimServer.model_validate(raw)  # raises ValidationError if a rule is broken
        if server.id in seen:
            raise ValueError(f"Duplicate server id: {server.id}")
        seen.add(server.id)
        servers.append(server)
    return servers


def load_servers(path: Path) -> list[SimServer]:
    return parse_servers(json.loads(Path(path).read_text(encoding="utf-8")))


def save_servers(path: Path, servers: Iterable[SimServer]) -> None:
    data = {
        "tick_seconds": 1,
        "servers": [server.model_dump() for server in servers],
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
            try:
                request = SimRequest.model_validate({**row, "seq": seq})
            except ValidationError as error:
                # Add the line number so the user can find the bad row (line 1 is the header)
                raise ValueError(f"requests.csv line {seq + 2}: {error}") from error
            if request.request_id in seen:
                raise ValueError(f"Duplicate request_id: {request.request_id}")
            seen.add(request.request_id)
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
