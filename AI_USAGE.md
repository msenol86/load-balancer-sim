# AI Usage Log

This document records how AI tools were used during this project: what was asked,
what the AI produced, and how each output was verified before it was accepted.

## Tools

| Tool | Model | Used for |
|---|---|---|
| Claude Code (desktop app) | Claude Opus 5.5 | Requirement analysis, design discussion, code generation, review |

## Working principles

- The AI proposes; I decide. Design decisions (scheduling strategy, execution model,
  rate limiting) are mine and are documented with their reasoning.
- No AI output is accepted without verification: running `validate_run.py`, running
  the test suite, or reading the code and checking it against the specification.
- Prompts below are summarized (and translated to English where needed);
  the intent and the outcome are kept intact.

---

## Session log

### 1. Requirement analysis

**Prompt (summary):** "Read the assignment PDF and the provided test data. Explain
what kind of project this is."

**AI output:**
- Summarized the requirements: a deterministic, tick-based load balancer simulation,
  a FastAPI backend, a server management dashboard (CRUD), and Docker Compose packaging.
- Ran the provided validator on the sample data to establish a baseline.
- Found an inconsistency between the PDF and `validate_run.py`:
  - The PDF's execution model allows **concurrent** requests per server, with CPU
    split evenly between running requests.
  - The validator rejects overlapping runs on the same server
    (`validate_run.py`, overlap check) and computes the finish time as
    `start + ceil(work_units / cpu_units_per_tick)`, i.e. the request gets the
    whole CPU. In practice it enforces **one request per server at a time**.
  - The validator checks memory per request only, not the total memory reserved
    on a server.

**Verification:**
- Ran `python validate_run.py --servers servers.json --requests requests.csv --run run.jsonl`
  on the provided sample. Result: `VALID`. The baseline works.
- Read the validator source myself to confirm the overlap check and the finish-time formula.

**Decision:** Follow the provided validator's model: each server runs one request at a
time with its full CPU. Reasons: passing the validator is the first evaluation criterion,
the provided sample `run.jsonl` uses this model, and it is the simplest to reason about.
The PDF's concurrent model is noted in the design doc as a possible extension.

---

### 2. Specification consistency review

**Prompt (summary):** "List the contradictions between the PDF and the validator,
with page and line references, so I can review them and ask the company if needed."

**AI output:** A list of the inconsistencies with PDF page and validator line references:
- Concurrent execution (PDF) vs. no overlapping runs per server (validator).
- CPU-sharing finish times (PDF p.5) vs. `ceil(work / cpu)` finish times (PDF p.3 and validator).
- Under the validator's model, the rate limit check can never fail.
- The validator does not check total reserved memory or per-tick CPU allocation.

It also drafted a clarification email to the company.

**Verification:** I went through the list myself and pushed back where the AI's explanation
was confusing. I first asked for the contradictions *inside the PDF* only (page 3's
`work_units / cpu_units_per_tick` formula vs. page 5's CPU sharing), then for the PDF vs.
validator ones, and asked for a concrete example until the difference was clear to me. The first
answer was long and mixed several kinds of issues; narrowing the question separated the real
contradictions from things the validator simply does not check.

**Decision:** I emailed the company the two points that affect the design (execution model,
rate limit). Their answer is in entry 5.

---

### 3. Simulation engine

**Prompt (summary):** "Write the simulation engine for the one-request-per-server model.
It must be deterministic and pass validate_run.py."

**AI output:** The `engine/` package:
- `models.py`: data types and simulation config.
- `loader.py`: reading/writing `servers.json`, `requests.csv` and `run.jsonl`.
- `strategies.py`: three interchangeable server selection strategies (`fastest`,
  `best_fit`, `round_robin`).
- `simulator.py`: the tick loop, with a fixed processing order inside each tick.
- `__main__.py`: command line entry point.

Overload handling is configurable: `max_queue_length` (0 = drop instead of queue) and
`max_wait_ticks` (timeout). Requests that no server can ever fit are dropped on arrival.

**Verification:**
- 10 unit tests (`python -m unittest discover -s tests -v`), all passing:
  - The output for the provided sample data contains exactly the same events as the
    provided sample `run.jsonl`.
  - The output passes the provided validator with every strategy.
  - Running twice gives identical output (determinism).
  - One test per overload case: queue full, zero queue, timeout, request too large,
    invalid request, no head-of-line blocking.
  - 40 random scenarios × 6 configurations, each checked with the provided validator.
- Ran the CLI and the validator manually: `RESULT: VALID`.

**Decision / changes I made:** I reviewed the generated code and requested several
corrections. See entry 4.

---

### 4. Code review: corrections I made to the AI's code

I read the generated engine code file by file. The AI's code worked and passed all tests,
but it did not follow current Python practice in several places. I asked for these changes:

| What I found | What I asked for | Why |
|---|---|---|
| Old `typing` syntax: `Optional[int]`, `List[...]`, `Dict[...]`, `Tuple[...]`, plus `from __future__ import annotations` | `int \| None`, built-in generics (`list[int]`, `dict[...]`), `collections.abc` for `Sequence` / `Iterable` | The project targets Python 3.14; the old aliases are outdated. |
| Event names and drop reasons as loose string constants | `StrEnum` classes: `EventType` and `DropReason` | Groups related values, catches typos, and makes type hints precise (`event: EventType` instead of `str`). |
| The temp file for atomic writes was named by hand (`<file>.tmp`) | `tempfile.mkstemp()`, with cleanup on failure | Python's standard library already provides unique temp files; a fixed name can collide, and a failed write left the temp file behind. |
| The strategy interface was a `typing.Protocol`, so `Fastest`, `BestFit` and `RoundRobin` never declared that they implement it | An abstract base class (`Strategy(ABC)` with an `@abstractmethod`), inherited explicitly by every strategy | The relationship is visible in the code, and Python itself raises `TypeError` if a strategy forgets to implement `choose`. |
| `simulate()` was one ~100-line function that kept changing shared state (`queue`, `running`, `events`) through a nested `emit` helper | One small function per tick step (`finish_requests`, `admit_arrivals`, `drop_timeouts`, `start_requests`, `enforce_queue_limit`, `next_tick`). Each step returns new values plus its events and never changes its inputs; `simulate()` is a short loop that passes values from step to step. I rejected module-level variables and a stateful class, which would only move the mutation elsewhere. | The tick can be read line by line without tracking hidden state, and each step can be understood and tested on its own. |
| Input validation written by hand (`validate_server`, manual checks in `load_requests`) | One Pydantic model per entity, with the rules declared in the model (`Field(gt=0)`, validators). The AI suggested keeping the engine free of Pydantic with separate dataclasses; I rejected that to avoid duplicate models. | FastAPI already depends on Pydantic; hand-written validation duplicates what it does better. _Done, one model at a time: `SimServer` (`validate_server` removed), `SimRequest` (field names match the CSV columns; bad rows are reported with their line number) and `SimulationConfig` (strategy is a `StrategyName` enum, negative limits rejected)._ |

I also questioned design choices to make sure I understood them before keeping them:
- Why `_atomic_write` exists: `open(path, "w")` empties the file first, so a crash or a
  concurrent reader can see a partial file; writing to a temp file and calling
  `os.replace` (an atomic rename on the same filesystem) avoids that.
- Why parameters use `Sequence[...]` instead of `list[...]`: `Sequence` marks the
  argument as read-only for the function (a type checker flags `.append()` and other
  changes) and accepts any ordered collection. I kept it as a convention: **parameters
  that are only read use `Sequence`, return values use concrete types like `list`.**
  Note that this is checked by the type checker only; Python does not block changes at
  runtime.
- Run versioning: the AI pointed out that timestamp-based versions would conflict with
  the PDF's requirement to version `run.jsonl` *deterministically*. I decided not to
  version runs and to overwrite `run.jsonl`, which the PDF allows.

**Verification:** After each change: all 10 tests pass, the validator reports
`RESULT: VALID`, and the regenerated `output/run.jsonl` is byte-for-byte identical to
the previous one (checked with `git diff`).

For the `simulate()` refactor I also compared the old and new versions directly: 3,500
random runs (500 scenarios × 7 configurations, including invalid requests, queue limits
and timeouts). All runs produced the same events. The only difference: when several
requests are dropped for `queue_full` in the same tick, they are now listed in queue
order instead of newest first.

**Takeaway:** The AI produced working code quickly, but it defaulted to older idioms and
hand-written code where the standard library or an existing dependency already solves
the problem. Reviewing every file myself was necessary, not optional.

---

### 5. Company clarification and draining servers (rate limit 0)

I emailed the company about the inconsistency found in entry 1. Their answer: follow
`validate_run.py` (one request per server at a time, full CPU); the default run must pass
the validator unchanged; the concurrent model is an optional extra behind a flag. They
also confirmed that in this model the rate limit only has an effect when it is 0, and
that the engine must still enforce it.

**Prompt (summary):** "Allow a rate limit of 0. Treat such a server as draining and log
a warning that it accepts no new requests."

**AI output:**
- The loader accepts `rate_limit_per_sec = 0` (negative values are still rejected).
- The AI pointed out a hang that allowing 0 alone would cause: a request that fits only
  on draining servers would wait in the queue forever. Such requests are now dropped on
  arrival as `no_server_fits`, which only counts servers with a rate limit above 0.
- `simulate()` logs one warning per draining server; the CLI prints it as
  `WARNING: Server 's2' is in draining mode ...`.

**Verification:**
- 5 new tests: a draining server is never used (and the run passes the validator), a
  request that fits only a draining server is dropped, the warning is logged once, the
  loader accepts 0 and rejects negative values. All 15 tests passed. (I later removed the
  warning test; the other four remain.)
- The default `output/run.jsonl` is unchanged, and the old-vs-new comparison on 3,500
  random runs still shows identical events.
- Ran the CLI with a draining server: warning printed, output `RESULT: VALID`.

**Decision:** Follow the validator's model as the company asked. The concurrent model is
not built; it is noted as a possible extension.

---

### 6. More code review, in both directions

I kept reading the code line by line. Changes I asked for:

| What I found | What I asked for | Why |
|---|---|---|
| `type Event = dict[...]`, and running requests as plain `(request, finish_t)` tuples | `Event` as a `TypedDict`; running requests as a `NamedTuple` (`job.request`, `job.finish_t`) | Fields have names and types instead of positions |
| Classes named `Request` and `Server` | `SimRequest` and `SimServer` | `Request` clashes with FastAPI's own `Request` class |
| `-(-a // b)` to round up | `math.ceil(a / b)` | Readable without explanation |
| `bisect_right` to find the next arrival; `sorted(arrivals)` on a dict | A plain loop; `sorted(arrivals.keys())` | Explicit is better than clever |
| `drop_timeouts` built two filtered lists | One loop, like `finish_requests` | Consistent and easier to follow |
| Tests loaded the validator with `importlib` tricks | `tools/` became a package: `from tools import validate_run` | A normal import |
| Tests compared events with `sorted(map(json.dumps(..., sort_keys=True)))` | `assertCountEqual` | The standard way to compare lists ignoring order |
| Tests in a few large classes, with magic numbers like `4` | A base class with shared setup per group, one class per test, and named class constants (`EXPECTED_DROP_TICK = MAX_WAIT_TICKS + 1`) | Each test states what it checks |
| No formatting rules | Black, isort and Ruff with line length 120 (`pyproject.toml`); the company's `validate_run.py` is excluded | Consistent style, checked by tools |

I also wrote some functions myself (`finish_requests`, `next_arrival`, `enforce_queue_limit`) and
asked the AI to review them. It found real bugs in my versions, for example:

- `list += "s1"` adds the characters `'s'` and `'1'`, and `list += some_dict` adds the dict's keys
  (should be `.append(...)`).
- An off-by-one in the queue limit (`>` instead of `>=` kept one request too many) and a missing
  `return`.
- Passing the wrong object to `make_event` (`job` instead of `job.request`).

I kept some suggestions out: for example a clearer rewrite of `RoundRobin.choose` (I kept the
original after the AI explained it step by step), and a cross-process determinism test with
different `PYTHONHASHSEED` values (the AI showed it would catch hash-order bugs; I decided not to
keep it).

**Verification:** After every change: the full test suite, the validator, `output/run.jsonl`
unchanged (checked with `git diff`), and the 3,500-run old-vs-new comparison of the engine.

---

### 7. Pydantic models

**Prompt (summary):** "Convert the models to Pydantic, one at a time. One model per entity; the
rules must live in the model."

**AI output and decisions:**
- `SimServer`: rules as `Field(gt=0)` and `Field(ge=0)` (rate limit 0 allowed); the hand-written
  `validate_server` is gone. Bad `servers.json` entries now report every broken field at once.
- `SimRequest`: first with aliases (`id` ← `request_id`, `arrival_t` ← `t`). I decided against two
  names per field: the fields are now named exactly like the CSV columns (`request_id`, `t`).
  `work_units <= 0` stays allowed in the model on purpose, so one bad row is dropped at runtime
  (`invalid_request`) instead of stopping the whole file. Rows that cannot be parsed fail with
  their line number.
- `SimulationConfig`: the strategy became a `StrategyName` enum, so a typo is rejected immediately;
  negative limits are rejected.
- For the `PUT` endpoint the AI first made `SimServer` inherit from a settings model. That moved
  `id` to the end of the API docs, so I asked for two independent models instead: `SimServer` in
  `engine/models.py`, and `UpdateSimServer` (no id) in `api/schemas.py`, which holds API-only models.

**Verification:** All tests after each model; the 3,500-run comparison; small CSV files with bad
values to check the error messages.

---

### 8. FastAPI backend

**Prompt (summary):** Endpoints one at a time: health, list, create, update, delete servers, reset,
list requests, run a simulation, download the latest `run.jsonl`.

**AI output:** `api/main.py` with all routes under `/api` (docs at `/api/docs`). File paths are
FastAPI dependencies, so the tests point the API at temporary files. Writes use the engine's atomic
write and a `threading.Lock` around read-modify-write. Errors: 409 duplicate id, 404 unknown id,
400 no servers, 422 invalid input.

**Decisions I made:**
- The AI proposed a "working copy" design (`runtime/servers.json`, copied from the defaults). I
  found it too complex and had it reverted. Instead, `data/servers.json` is edited directly, and
  `POST /api/servers/reset` restores it from `data/servers-default.json` (first from a list in the
  code; I then asked to remove that duplicate and read the file).
- The sample-data tests broke when I changed `data/servers.json` through the API docs page,
  because they read that file. I added `data/servers-default.json` and pointed those tests at it.
- I moved all routes under `/api` so the frontend proxy only has to forward one path.

**Verification:** 24 API tests, including every error case, all on temporary files. Each endpoint
was also called on a real Uvicorn server pointed at a scratch copy of the data, and the resulting
`run.jsonl` was checked with the validator.

---

### 9. React dashboard

**Prompt (summary):** "A very simple React dashboard in `frontend/`, in the same repository."

**AI output:** A Vite + React app: a server table (add, inline edit, delete, reset), a simulation
panel (strategy, limits, summary, download link), and a "Show requests" button.

**Decisions I made:**
- Same repository, not a separate one: the submission is one link, and `docker compose up` must
  start everything.
- No CORS: the Vite dev server (and later nginx) forwards `/api` to the backend, so the browser sees
  one origin.
- A standard Vite build (Node.js LTS installed for development) rather than React without a build step.
- The requests first opened in a modal; I asked for a scrollable box below the button instead.

**Verification:** `npm run lint` and `npm run build`; every flow clicked through in a browser against
a real backend that used scratch copies of the data files, so my own data stayed untouched. One problem
found that way: the running Vite dev server cached a half-edited file and showed a blank page; a
reload after touching the file fixed it.

---

### 10. Replay visualization

I still did not fully understand round robin, so I asked for a tick-by-tick visualization.

**AI output:** A replay panel built only from `run.jsonl` (no backend change): a timeline with one
row per tick and one column per server, the queue length, Play/Pause/Prev/Next, a speed choice, and
the state at the current tick (servers, waiting queue, events in processing order).

**Decisions I made:** I asked to rotate the table (ticks as rows), since runs can be long but there
are only a few servers.

**What I learned:** With the sample data, `round_robin` and `fastest` gave the same result. The AI
explained why (they only differ when several servers are free and the next one in the rotation is
the slower one) and suggested a setup to see it: a slow `s1` and a fast `s2`. In the replay, round
robin then puts the large `r1` on the slow server for 20 ticks.

**Verification:** Stepped through the sample run in the browser and compared each tick with the
same run worked out by hand earlier (r3 waits at tick 1 and starts on `s1` at tick 2).

---

### 11. Docker

**AI output:** A backend image (`python:3.14-slim`, only the runtime dependencies), a two-stage
frontend image (Node builds, nginx serves and forwards `/api`), and `docker-compose.yml`: one
published port (8080), a healthcheck on `/api/health`, and `data/` and `output/` mounted from the
project folder.

**Verification:** Before the first container run, the AI checked the parts that do not need Docker:
it started the backend from only the files the image copies, ran the healthcheck command, and did a
clean `npm ci` + `npm run build`. I then ran `docker compose up --build` in GitHub Codespaces: the
dashboard and API worked through nginx.

**ARM64 (Apple Silicon) check:** many reviewers use ARM Macs, while Codespaces runs on x86. I asked
whether anything could break on ARM. The AI checked the only native code in the project: PyPI has a
Linux ARM64 wheel of `pydantic_core` for Python 3.14, and `package-lock.json` includes the Linux ARM64
(musl) builds of `rolldown`, `lightningcss` and `oxlint`. I then built both images for ARM64 in the
Codespace with emulation (`docker buildx build --platform linux/arm64`); both built without errors.

---

### 12. Documentation

**AI output:** `README.md` (Docker-only run instructions, data files, local development) and
`DESIGN.md` (architecture, execution model, tick order and tie-breaking, scheduling, rate limiting,
overload handling, storage, assumptions and trade-offs, testing).

**Verification:** I had the AI check every claim in `DESIGN.md` against the current code. It
corrected two sentences that were too broad: not every loading error names a line number, and the
sample-run test is skipped when the company's sample file is missing. I asked for explanations of
parts I did not understand (for example the Docker bind mounts).

---

## Summary

- **What the AI did well:** reading the specification quickly, finding the PDF/validator
  contradiction, writing working code with tests, and verifying its own changes (validator runs,
  old-vs-new comparisons, browser checks).
- **Where I had to step in:** outdated idioms, overly clever code, designs more complex than needed
  (the working copy), and explanations that were too long. I reviewed every file and asked for
  changes until I could explain each part myself.
- **Verification was never skipped:** every change ran against the test suite and the provided
  validator, and the default `run.jsonl` was checked to stay identical.

---

<!--
Template for new entries:

### N. <Title>

**Prompt (summary):**

**AI output:**

**Verification:**

**Decision / changes I made:**
-->
