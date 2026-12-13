# Design

This document explains how the load balancer simulation works and why it is built this way:
the system architecture, the execution model, the scheduling and rate limiting strategies,
how overload is handled, and the main assumptions and trade-offs.
How AI was used is documented separately in [AI_USAGE.md](AI_USAGE.md).

## 1. System architecture

```
 Browser
    │  http://localhost:8080
    ▼
┌───────────────────────────┐        ┌──────────────────────────────────────┐
│ frontend container        │ /api/* │ backend container                    │
│ nginx                     │───────▶│ FastAPI (api/)                       │
│  - serves the React app   │        │  - server CRUD, runs simulations     │
│  - forwards /api/* calls  │        │  - calls the engine (engine/)        │
└───────────────────────────┘        └──────────────┬───────────────────────┘
                                                    │ reads / writes
                                                    ▼
                                     data/servers.json          (current servers)
                                     data/servers-default.json  (original servers, read only)
                                     data/requests.csv          (input, read only)
                                     output/run.jsonl           (latest run)
```

The code is split into three layers. Each one only depends on the one below it:

| Layer | Folder | Responsibility |
|---|---|---|
| Engine | `engine/` | The simulation itself: models, file loading, scheduling strategies, the tick loop. No web code. Usable on its own (`python -m engine`). |
| API | `api/` | FastAPI. Turns HTTP requests into engine calls; stores servers in `servers.json`. |
| Dashboard | `frontend/` | React (Vite). Server management, running simulations, tick-by-tick replay. |

**Why the engine has no web code:** the simulation can be tested, run from the command line, and
reused by the API without any HTTP involved. The API is a thin layer around it.

**No CORS:** the browser only ever talks to one origin. In development the Vite dev server forwards
`/api/*` to the backend; in Docker nginx does the same. The backend therefore needs no CORS settings.

### API

All routes are under `/api` (interactive docs: `/api/docs`).

| Method and path | What it does |
|---|---|
| `GET /api/health` | Liveness check (used by the Docker healthcheck) |
| `GET /api/servers` | List the current servers |
| `POST /api/servers` | Add a server (409 if the id exists) |
| `PUT /api/servers/{id}` | Change a server's settings (the id comes from the URL and cannot change; 404 if unknown) |
| `DELETE /api/servers/{id}` | Remove a server (404 if unknown) |
| `POST /api/servers/reset` | Replace the current servers with `servers-default.json` |
| `GET /api/requests` | List the requests from `requests.csv` |
| `POST /api/simulations` | Run a simulation with the current servers, write `run.jsonl`, return a summary |
| `GET /api/simulations/latest` | Download the latest `run.jsonl` |

Invalid input gets a 422 response that names every broken field (Pydantic validation).

### Data models

`SimServer`, `SimRequest` and `SimulationConfig` are Pydantic models in `engine/models.py`. Their
validation rules are declared on the fields (for example `cpu_units_per_tick > 0`,
`rate_limit_per_sec >= 0`), so the same rules apply to files, API input and the CLI.
API-only shapes (the `PUT` body without an id, the simulation summary) live in `api/schemas.py`.

## 2. Execution model

The PDF describes two models that contradict each other:

- **Section 4 (Execution Model):** a server runs several requests at once and splits its CPU between them.
- **`validate_run.py`:** a request runs alone on its server with the full CPU, and the finish time must be
  `start + ceil(work_units / cpu_units_per_tick)`; overlapping runs on one server are errors.

I asked the company which one to follow. Their answer: **follow `validate_run.py`**. The default run
must pass the validator unchanged; the concurrent model is an optional extra behind a flag.

So the engine implements:

- **One request per server at a time**, using the server's full CPU.
- **Runtime** = `ceil(work_units / cpu_units_per_tick)` ticks. A request that needs 1.5 ticks occupies
  the server for 2.
- **Memory:** a request can only run on a server with `mem_mb >= request.mem_mb`. With one request per
  server, this is also the total memory in use.
- **Time:** discrete ticks, 1 tick = 1 second (`tick_seconds` must be 1).

The concurrent model is not built. It would fit in as a second execution mode selected by a config flag:
the tick loop stays the same, but "running" becomes a list of requests per server, and each tick
divides the CPU between them.

## 3. The tick loop and determinism

Every tick `t` is processed in the same fixed order. That order is also the order of the events in
`run.jsonl`:

1. **Finish** — requests whose finish tick is `t` free their server (in server id order). A server freed
   at tick `t` can start a new request in the same tick.
2. **Arrive** — requests with arrival tick `t` are read in `requests.csv` order. Requests that can never
   run are dropped here (see section 6).
3. **Timeout** — queued requests that have waited more than `max_wait_ticks` are dropped.
4. **Start** — the queue is scanned in FIFO order and every request that can start now is started
   (see section 4).
5. **Queue limit** — if more than `max_queue_length` requests are still waiting, the newest are dropped.

Each step is a small function that takes the current state and returns the new state plus the events
it produced, without changing its inputs. `simulate()` is a short loop that passes the state from step
to step.

**Skipping empty ticks:** when nothing is waiting, nothing can happen before the next arrival or the
next finish, so the loop jumps straight there. This changes only speed, not the output.

### Tie-breaking rules

Every choice that could go more than one way has a fixed rule:

| Situation | Rule |
|---|---|
| Several requests arrive at the same tick | Their row order in `requests.csv` |
| Order in which waiting requests get a server | FIFO: arrival tick, then row order in `requests.csv` |
| Several servers finish at the same tick | Server id order |
| A strategy rates several servers equally | Lowest server id |
| Round robin turn order | Server ids, sorted |
| Several requests exceed the queue limit at once | The newest are dropped, in queue order |

The code uses no randomness, no clocks, and does not depend on the iteration order of sets or hash
values. The same `servers.json`, `requests.csv` and configuration always produce a byte-identical
`run.jsonl`; running again overwrites it with the same content.

## 4. Scheduling

**FIFO with backfilling.** The waiting queue is scanned from the oldest request to the newest. For each
request, the candidates are all servers that can start it right now:

- the server is idle,
- it has enough memory,
- it has not reached its rate limit in this tick.

If there are candidates, the strategy picks one. If there are none, the request keeps its place in the
queue and the scan continues with the next request.

**Why backfilling (no head-of-line blocking):** a large request that waits for the one big server does
not block small requests behind it that fit on other idle servers. It also cannot starve: the queue is
always scanned oldest first, so when the big server becomes free, the oldest request that fits on it
gets it before any request that arrived later.

### Strategies

The strategy only decides *which* of the candidate servers to use. It is chosen per run
(`SimulationConfig.strategy`, the dashboard, or `--strategy` on the CLI):

| Strategy | Picks | Idea |
|---|---|---|
| `fastest` (default) | The server that finishes the request soonest (shortest runtime) | Minimize the time each request takes |
| `best_fit` | The server with the least memory that still fits | Keep big servers free for big requests |
| `round_robin` | The next server in id order, skipping servers that cannot take the request | Spread requests evenly, ignoring speed |

All strategies inherit from one abstract base class (`Strategy.choose`), so a new strategy is one new
class plus one line in `make_strategy`.

Round robin only behaves differently from `fastest` when several servers are free at the same moment
and the next server in the rotation is a slower one. With the small sample data the strategies give
the same result; with an unequal setup (for example a slow `s1` and a fast `s2`) the difference shows
clearly in the dashboard's replay.

## 5. Rate limiting

`rate_limit_per_sec` is enforced as the validator defines it: at most that many `REQUEST_STARTED`
events per server per tick. The engine counts the starts of each server during step 4 and resets the
count every tick; a server whose count has reached its limit is no longer a candidate in that tick.

In this execution model a server runs one request at a time, and every request takes at least one
tick, so a server can start at most one request per tick anyway. The company confirmed this: the limit
has no practical effect unless it is **0**. The engine still enforces it for every value.

**Rate limit 0 = draining.** A server with limit 0 never starts a request. This is how a server is
taken out of service without deleting it. The engine:

- logs a warning for each draining server when a simulation starts,
- does not count draining servers when deciding whether a request can run anywhere. Without this, a
  request that only fits on a draining server would wait in the queue forever (and the simulation
  would never end); instead it is dropped on arrival as `no_server_fits`.

## 6. Overload handling

By default the queue is unbounded and requests wait as long as needed. Two optional limits make the
system drop work instead (`SimulationConfig`, also available in the dashboard and the CLI):

| Setting | Effect | Drop reason |
|---|---|---|
| `max_queue_length` | After starting what can start, at most this many requests may wait; the newest are dropped. `0` means "never queue": a request that cannot start immediately is dropped. | `queue_full` |
| `max_wait_ticks` | A request that has waited longer than this is dropped. | `timeout` |

Requests are also dropped on arrival, regardless of the settings, when they can never run:

| Drop reason | When |
|---|---|
| `invalid_request` | `work_units <= 0` or `mem_mb < 0` |
| `no_server_fits` | No non-draining server has enough memory |

Every drop is a `REQUEST_DROPPED` event with a `reason` field. The validator accepts the extra field.

**Why drop invalid rows instead of rejecting the file:** one bad request should not stop a whole run,
for example when new test data is introduced. Files that cannot be read correctly (a missing column,
text where a number is expected, a negative arrival tick, a duplicate id) do stop loading with a clear
error, because the validator cannot process such a file either. For an invalid value, the error names
the line in `requests.csv`.

## 7. Storage and concurrency

Servers are stored in `data/servers.json`, not in a database. The data is a short list, there is one
user, and the file is exactly the input format the simulation needs.

- **Atomic writes:** every write goes to a temporary file in the same folder, which then replaces the
  real file with `os.replace` (an atomic rename). A crash or a concurrent reader never sees a
  half-written `servers.json` or `run.jsonl`.
- **A lock around read-modify-write:** FastAPI runs the endpoints in a thread pool, so two requests can
  change the servers at the same time. Each change (read the file, check, write) holds a
  `threading.Lock`, so no update is lost.
- **Defaults:** `data/servers-default.json` is the company's original file. It is never changed;
  `POST /api/servers/reset` copies it into `servers.json`.

## 8. Assumptions and trade-offs

- **Validator model over Section 4:** confirmed by the company (section 2).
- **Event timing:** events at tick `t` describe the state after tick `t` is processed. A request
  finishing at `t` frees its server for a start at the same `t`, which is what the validator expects
  (its overlap check treats runs as `[start, finish)`).
- **`run.jsonl` is overwritten** on every run, not versioned. The PDF allows either; the content is
  deterministic.
- **Files instead of a database:** simpler and enough for one user and one backend process. Running
  several backend processes at once would need a file lock or a database.
- **No authentication:** the dashboard and API are meant for local use.
- **Only one `requests.csv`:** the dashboard shows the requests but cannot change them; the task treats
  them as given input.
- **The replay shows only servers that started something:** it is rebuilt from `run.jsonl`, which has
  no event for an unused (for example draining) server.
- **Docker bind mounts:** `data/` and `output/` are mounted from the project folder, so changes and
  results are visible on the host. On Linux, files the container writes belong to root.

## 9. Testing

- **Engine:** the output for the sample data matches the provided sample `run.jsonl` (this test is
  skipped when that file, which is not part of the repo, is missing); it passes the validator with
  every strategy; runs are repeatable; every overload and draining case has a test.
- **Randomized check:** 40 random scenarios × 6 configurations, each validated with `validate_run.py`
  and run twice to confirm determinism.
- **API:** every endpoint, including error cases (409, 404, 422, 400). Tests use temporary files, so
  they never touch `data/` or `output/`.

Run them with `python -m unittest discover -s tests -v` (see the README).
