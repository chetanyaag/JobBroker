# Shared GPU Broker backend

The backend is a FastAPI service backed by SQLite. It simulates a shared GPU
job queue; it makes no cloud API calls and does not execute real jobs. Time
advances only through the simulator endpoint or trace replay—there are no
real-time sleeps or background workers.

See the [project README](../README.md) for the full application overview and
the [frontend README](../frontend/README.md) to run the dashboard.

## Setup and run

Python 3.10+ is required. Run these commands from the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload
```

The interactive API docs are available at
[`http://127.0.0.1:8000/docs`](http://127.0.0.1:8000/docs).

## Run the full app with Docker

From the repository root, build and start the backend, frontend, and persistent
SQLite volume together:

```bash
docker compose up --build
```

The dashboard is at `http://localhost:8080`; API docs are available through
the frontend at `http://localhost:8080/api/docs` or directly at
`http://localhost:8001/docs`. Stop the stack with `Ctrl+C` or
`docker compose down`. The `broker_data` volume preserves the database between
container restarts. Remove that volume only when you intend to delete the
stored data. Set `FRONTEND_PORT` or `BACKEND_PORT` to change the host ports.

The default database is `./broker.db` in the current working directory, and
simulated time starts at `2025-03-03T00:00:00Z`. The schema is created
automatically on startup. SQLite stores jobs, nodes, events, the simulated
clock, and cost entries.

### Configuration

Set these environment variables before starting the service:

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./broker.db` | SQLAlchemy database URL |
| `SIMULATED_START_TIME` | `2025-03-03T00:00:00Z` | Initial simulated time (ISO-8601) |
| `IDLE_TIMEOUT_MINUTES` | `10` | Minutes before an idle node is reaped |
| `PRIORITY_AGING_MINUTES` | `60` | Waiting time between priority promotions |
| `READINESS_FAILURE_PROBABILITY` | `0.03` | Probability that a launched node fails readiness |
| `CAPACITY_FAILURE_PROBABILITY` | `0` | Probability of a simulated provider capacity error |
| `PROVIDER_RANDOM_SEED` | `7` | Seed for reproducible provider behavior |

Mutating endpoints use SQLite `BEGIN IMMEDIATE` transactions so scheduling and
GPU reservations are serialized within this single service instance.

## API overview

All routes are served at the root path (for example, `POST /jobs`).

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/jobs` | Submit a job |
| `GET` | `/jobs` | List jobs |
| `GET` | `/jobs/{job_id}` | Get a job and its event history |
| `POST` | `/jobs/{job_id}/cancel` | Cancel a queued or running job |
| `GET` | `/queue` | List queued jobs |
| `GET` | `/nodes` | List nodes |
| `GET` | `/cost` | Get total and per-team costs |
| `POST` | `/simulator/advance` | Advance simulated time |

Example request to submit a job:

```http
POST /jobs
Content-Type: application/json
```

```json
{
  "team": "vision",
  "requested_gpus": 2,
  "estimated_minutes": 30,
  "priority": "normal",
  "idempotency_key": "client-job-123"
}
```

GPU count must be 1, 2, 4, or 8. Reusing an idempotency key returns its
original job. API jobs use their estimated duration as their simulated actual
duration. Cancellation is allowed only for queued or running jobs; cancelling
a terminal job returns HTTP 409.

`GET /cost` accepts optional `start_time`, `end_time`, and `team` query
parameters. Time windows use `[start_time, end_time)` semantics. The clock is
simulated UTC. Advancing it processes node readiness/failure, job completion,
scheduling retries, and idle reaping without waiting in real time.

## Scheduling and accounting

- The scheduler considers job estimates; simulated completion uses
  `actual_minutes`.
- Teams get one dispatch opportunity per round. Each team's jobs are ordered
  by high/normal/low priority and then FIFO. Waiting jobs are promoted one
  priority level per aging interval, up to high.
- High priority does not preempt running jobs. A node hosts concurrent jobs
  from only one team.
- Queued jobs can reserve GPUs on compatible launching nodes and remain queued
  until the node is ready.
- Provider capacity errors and failed readiness keep jobs queued. Retries use
  exponential backoff, starting at five minutes and capped at one hour.
- Nodes are selected by best fit; new launches use the smallest node type that
  can satisfy the request. At most ten launching or ready nodes may exist.
- Node rates are `$1.00`, `$4.50`, and `$8.50` per hour for `gpu-s`, `gpu-m`,
  and `gpu-l`. Billing starts at launch, accrues per second, and has a
  ten-minute minimum. Failed launches are billed too.
- Busy-node cost is allocated to that node's team. Idle cost goes to the last
  team that used the node; before first use it is reported as
  `shared/unallocated`.

## Trace replay

The included trace is `backend/01a_trace.csv`. Run both the priority/aging
policy and a FIFO-with-round-robin alternative from the repository root:

```bash
PYTHONPATH=backend python -m app.replay backend/01a_trace.csv
```

Replay normalizes timestamps to UTC and sorts rows chronologically. It reports
p50/p95 wait, outcomes, GPU-hours, and cost by team and policy. Rows with
unsupported GPU counts or invalid fields are rejected and counted; duplicate
rows are preserved. Trace `actual_minutes` is used as simulated runtime after
start.

With the included trace and default settings, 494 rows parse; two requests
(3 GPUs and 16 GPUs) are rejected, leaving 492 replayed jobs. Both policies
use 2,103.70 GPU-hours. Priority/aging costs `$3,223.74`; FIFO costs
`$3,305.23`. Results are deterministic for the same trace, settings, and
random seed.

## Tests

Run from the repository root with the project virtual environment active:

```bash
PYTHONPATH=backend python -m pytest -q backend/tests
```

The tests cover submission, idempotency and validation, team isolation,
sharing, priority and FIFO order, aging, round-robin fairness, provider
failures, capacity limits, cancellation and completion, reaping, billing, and
restart recovery.

## Scope and limitations

- This is a deterministic single-process simulator, not a production
  multi-worker scheduler. SQLite writes are serialized locally, but distributed
  locking is not implemented.
- Scheduling runs on submissions, simulator advances, and startup recovery;
  it does not run a real-time polling worker.
- Schema creation uses SQLAlchemy `create_all`; no migration tool is included.
- Trace replay runs in memory and does not write replay results into the
  service database.
