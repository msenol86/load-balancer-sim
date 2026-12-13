# Load Balancer Simulation

A deterministic, tick-based load balancer simulation with a FastAPI backend and a React dashboard.

- **Engine** (`engine/`): distributes the requests from `requests.csv` over the servers in `servers.json`,
  one tick (= 1 second) at a time, and writes every event to `run.jsonl`.
- **Backend** (`api/`): FastAPI. Manages the servers and runs simulations. All routes are under `/api`.
- **Dashboard** (`frontend/`): React. Add, edit and delete servers, run simulations, and replay a run tick by tick.

- **Design** (architecture, execution model, scheduling, rate limiting, overload handling, assumptions
  and trade-offs): [DESIGN.md](DESIGN.md)
- **How AI was used:** [AI_USAGE.md](AI_USAGE.md)

## How to run (Docker only)

Requirements: Docker with Docker Compose. Nothing else needs to be installed.

```
docker compose up --build
```

Then open:

- Dashboard: http://localhost:8080
- API docs (interactive): http://localhost:8080/api/docs

Stop with `Ctrl+C`, or `docker compose down`.

The backend works on the project's own `data/` and `output/` folders (they are mounted into the container):

| File | What it is |
|---|---|
| `data/servers.json` | The current servers. Changed through the dashboard or the API. |
| `data/servers-default.json` | The original servers. "Reset to default servers" copies it into `servers.json`. Never changed. |
| `data/requests.csv` | The incoming requests. Read only. |
| `output/run.jsonl` | The result of the latest simulation run. Every run overwrites it. |

### Run the simulation and the validator from the command line

With the containers running:

```
docker compose exec backend python -m engine
docker compose exec backend python tools/validate_run.py --servers data/servers.json --requests data/requests.csv --run output/run.jsonl
```

`python -m engine --help` lists the options (strategy, queue limit, timeout).

## Local development (without Docker)

Backend (Python 3.14), from the project root:

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m uvicorn api.main:app --reload
```

Frontend (Node.js), in `frontend/`:

```
npm install
npm run dev
```

Then open http://localhost:5173. The Vite dev server forwards `/api/...` to the backend on port 8000.

Tests and checks:

```
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe -m black --check .
.venv\Scripts\python.exe -m isort --check-only .
.venv\Scripts\python.exe -m ruff check .
```

(On Linux and macOS, use `.venv/bin/python` instead of `.venv\Scripts\python.exe`.)
