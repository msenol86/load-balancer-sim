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
what kind of project this is and how much effort it needs."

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

### 2. Development environment

**Prompt (summary):** "The project requires Docker Desktop, but I don't want to install
it on this machine. What do you recommend?"

**AI output:** Suggested developing the engine locally with plain Python (no Docker
needed) and running `docker compose up` in GitHub Codespaces, which comes with Docker
preinstalled. Optionally, a GitHub Actions workflow could build the images and run the
validator on every push.

**Decision:** _TODO_

---

### 3. Specification consistency review

**Prompt (summary):** "List the contradictions between the PDF and the validator,
with page and line references, so I can review them and ask the company if needed."

**AI output:** A list of the inconsistencies with PDF page and validator line references:
- Concurrent execution (PDF) vs. no overlapping runs per server (validator).
- CPU-sharing finish times (PDF p.5) vs. `ceil(work / cpu)` finish times (PDF p.3 and validator).
- Under the validator's model, the rate limit check can never fail.
- The validator does not check total reserved memory or per-tick CPU allocation.

It also drafted a clarification email to the company.

**Verification:** _TODO: check each item against the PDF and the validator source myself._

**Decision:** _TODO: send the email or not; chosen execution model._

---

### 4. Simulation engine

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
corrections. See entry 5.

---

### 5. Code review: corrections I made to the AI's code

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

### 6. Company clarification and draining servers (rate limit 0)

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
  loader accepts 0 and rejects negative values. All 15 tests pass.
- The default `output/run.jsonl` is unchanged, and the old-vs-new comparison on 3,500
  random runs still shows identical events.
- Ran the CLI with a draining server: warning printed, output `RESULT: VALID`.

**Decision:** Follow the validator's model as the company asked. The concurrent model is
not built; it is noted as a possible extension.

---

<!--
Template for new entries:

### N. <Title>

**Prompt (summary):**

**AI output:**

**Verification:**

**Decision / changes I made:**
-->
