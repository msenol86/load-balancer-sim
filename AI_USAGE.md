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

**Decision / changes I made:** _TODO: review the code and note anything I changed._

---

<!--
Template for new entries:

### N. <Title>

**Prompt (summary):**

**AI output:**

**Verification:**

**Decision / changes I made:**
-->
