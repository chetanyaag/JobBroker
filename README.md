# Shared GPU Job Broker

A small FastAPI/SQLite simulation of a shared GPU job broker. It makes no cloud
API calls and does not execute real jobs. Time advances only through the
simulator endpoint or trace replay; there are no real-time sleeps or background
workers.

For focused setup guides, see the [backend README](backend/README.md) and
[frontend README](frontend/README.md).

## Dashboard preview

![Shared GPU Job Broker dashboard](docs/dashboard.png)
![Shared GPU Job Broker dashboard](docs/dashboard_2.png)

The dashboard provides an overview of jobs, GPU nodes, simulated time,
utilization, and accrued cost. It also exposes the jobs, nodes, and cost report
views used to inspect broker activity.

![Job management dashboard](docs/job.png)

The jobs view provides submission, filtering, status tracking, details, and
cancellation controls for workloads in the shared GPU queue.

![GPU nodes dashboard](docs/nodes.png)

The GPU nodes view shows node readiness, GPU allocation and utilization, team
assignment, launch time, and hourly price.

![Cost reports dashboard](docs/costs.png)

The cost reports view summarizes simulated provider charges and GPU-hours by
team, including job compute and idle node costs.

## Architecture

```mermaid
flowchart LR
    Browser["React + TypeScript dashboard"]
    Nginx["Nginx reverse proxy"]
    API["FastAPI application"]
    Services["Scheduler, simulator, node manager, billing"]
    SQLite[("SQLite database")]
    Trace["Trace replay CLI"]
    Replay["In-memory replay engine"]

    Browser -->|"HTTP / JSON"| Nginx
    Nginx -->|"/api routes"| API
    API --> Services
    Services --> SQLite
    Trace --> Replay
    Replay -->|"Priority/aging or FIFO policy"| API
```

- The React/Vite frontend provides the dashboard and calls the existing REST
  API through nginx in Docker or Vite's development proxy.
- FastAPI exposes the job, node, cost, queue, and simulator endpoints.
- SQLite is the source of truth for jobs, nodes, events, the simulated clock,
  reservations, and cost entries.
- The service layer coordinates scheduling, GPU allocation, provider
  simulation, node lifecycle, cancellation, billing, and startup recovery.
- Trace replay runs separately in memory and compares scheduling policies
  without modifying the service database.

## Run

Python 3.10+ is required.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload
```

### Run the full app with Docker

With Docker and the Compose plugin installed, start both services with one
command from the repository root:

```bash
docker compose up --build
```

Open the dashboard at `http://localhost:8080`, the proxied API docs at
`http://localhost:8080/api/docs`, or the backend directly at
`http://localhost:8001/docs`. Stop the services with `Ctrl+C` or
`docker compose down`. The SQLite database is stored in the Compose
`broker_data` volume and persists when the services are stopped. Set
`FRONTEND_PORT` or `BACKEND_PORT` to change the host ports.

By default the database is `./broker.db` and simulated time starts at
`2025-03-03T00:00:00Z`. Configure with:

- `DATABASE_URL` (defaults to `sqlite:///./broker.db`)
- `SIMULATED_START_TIME` (ISO-8601 timestamp)
- `IDLE_TIMEOUT_MINUTES` (defaults to 10)
- `PRIORITY_AGING_MINUTES` (defaults to 60)
- `READINESS_FAILURE_PROBABILITY` (defaults to 0.03)
- `CAPACITY_FAILURE_PROBABILITY` (defaults to 0; capacity bursts can also be
  injected in tests)
- `PROVIDER_RANDOM_SEED` (defaults to 7)

The schema is created automatically on startup. SQLite is the source of truth
for jobs, nodes, events, the simulated clock, and cost entries. The simulator
processes due events at startup and when time is advanced.
Mutating endpoints use SQLite `BEGIN IMMEDIATE` transactions so scheduling
and GPU reservations are serialized within this single service instance.

## API

Interactive API documentation is available at `/docs`.

### Submit a job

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
original job. API jobs use their estimate as their simulated actual duration,
because callers do not supply an actual duration.

### Read and cancel jobs

```http
GET /jobs
GET /jobs/{job_id}
POST /jobs/{job_id}/cancel
GET /queue
```

Cancellation is allowed only for queued or running jobs; cancelling a terminal
job returns HTTP 409.

### Nodes, cost, and simulated time

```http
GET /nodes
GET /cost?start_time=2025-03-03T00:00:00Z&end_time=2025-03-04T00:00:00Z
GET /cost?start_time=2025-03-03T00:00:00Z&end_time=2025-03-04T00:00:00Z&team=vision
POST /simulator/advance
Content-Type: application/json
```

```json
{"minutes": 10}
```

The clock is simulated UTC. Advancing it processes node readiness/failure,
job completion, scheduling retries, and idle reaping without waiting in real
time. `/cost` reports totals and per-team job/idle cost. Time windows use
`[start_time, end_time)` semantics.

## Sample API Workflow

These examples call the backend directly. With Docker Compose, use
`http://localhost:8001`; with the local `uvicorn` command above, use
`http://localhost:8000`. The API does not require authentication.

```bash
BASE_URL=http://localhost:8001
```

### 1. Submit a job

Use a unique idempotency key for each new submission. Reusing the key returns
the original job. This example submits a 2-GPU, 30-minute job for `vision`:

```bash
curl -sS -X POST "$BASE_URL/jobs" \
  -H "Content-Type: application/json" \
  -d '{
    "team": "vision",
    "requested_gpus": 2,
    "estimated_minutes": 30,
    "priority": "normal",
    "idempotency_key": "sample-vision-job-001"
  }'
```

The response is a `JobRead` object. For example, a job still waiting for a
ready node has this shape; an available node may let it start immediately:

```json
{
  "id": "<generated UUID>",
  "team": "vision",
  "requested_gpus": 2,
  "estimated_minutes": 30,
  "priority": "normal",
  "status": "queued",
  "node_id": null,
  "submitted_at": "<UTC timestamp>",
  "started_at": null,
  "completed_at": null
}
```

Copy the response `id` into `JOB_ID` before running the following commands:

```bash
JOB_ID='paste-generated-id-here'
```

### 2. Check job status

```bash
curl -sS "$BASE_URL/jobs/$JOB_ID"
```

This returns `JobDetail`: the `JobRead` fields above plus an `events` array
containing `event_type`, `timestamp`, and `details` for recorded job events.
The status values are `queued`, `running`, `succeeded`, `failed`, and
`cancelled`. Jobs submitted through `POST /jobs` use their estimate as their
simulated duration and have a `succeeded` outcome. Provider capacity or node
readiness failures leave a job queued for retry; they do not fail the job.

### 3. Inspect the queue

```bash
curl -sS "$BASE_URL/queue"
```

This returns an array of queued `JobRead` objects. The endpoint lists them by
submission time and ID; this is not the scheduler's dispatch order. Scheduling
orders jobs within each team by high, normal, then low priority, then submission
time (with the idempotency key as a tie-breaker). Teams take turns in rotating
rounds. By default, each 60 minutes of waiting promotes a job one priority
level, up to high. High priority does not preempt running jobs.

### 4. Inspect GPU nodes

```bash
curl -sS "$BASE_URL/nodes"
```

This returns an array of `NodeRead` objects, including node type, GPU totals,
allocated and reserved GPUs, team assignment, timestamps, hourly price, and
status. Implemented node statuses are `launching`, `ready`, `failed`, and
`terminated`. A failed launch leaves its job queued for retry; idle ready nodes
are terminated by the simulator after the configured idle timeout.

### 5. Advance simulated time

```bash
curl -sS -X POST "$BASE_URL/simulator/advance" \
  -H "Content-Type: application/json" \
  -d '{"minutes": 10}'
```

`minutes` must be greater than 0 and no more than 10,080. The response contains
`simulated_time` and `processed_events`. Advancing time processes node
readiness or failure, queued-job retries, job completions, and idle-node
reaping; it does not wait in real time. Once a node is ready, the scheduler
starts eligible queued work. If provisioning fails, inspect the job and nodes
again and advance simulated time to reach retry events.

### 6. Verify job execution

```bash
curl -sS "$BASE_URL/jobs/$JOB_ID"
```

When the assigned node is ready and capacity is available, the job transitions
to `running`. For this example, the API uses the 30-minute estimate as the
simulated runtime. After confirming the job is running, advance another 30
simulated minutes and retrieve it again:

```bash
curl -sS -X POST "$BASE_URL/simulator/advance" \
  -H "Content-Type: application/json" \
  -d '{"minutes": 30}'
curl -sS "$BASE_URL/jobs/$JOB_ID"
```

The normal API-submission path then reaches the terminal status `succeeded`.

### 7. Cancel a job

Cancellation is available only while the same job is `queued` or `running`.
Use this instead of advancing the running job to completion above; a completed
job cannot be cancelled and returns HTTP 409.

```bash
curl -sS -X POST "$BASE_URL/jobs/$JOB_ID/cancel"
```

The endpoint returns the same `JobRead` response shape with status `cancelled`
and `completed_at` set. Cancelling a queued job releases any GPU reservation;
cancelling a running job releases its GPU allocation.

### 8. Retrieve a cost report

```bash
curl -sS "$BASE_URL/cost?team=vision"
```

`start_time` and `end_time` are optional ISO-8601 query parameters; without
them, the report covers recorded history through the current simulated time.
The response contains `start_time`, `end_time`, `team_filter`, `total_cost`,
`total_gpu_hours`, `job_compute_cost`, `idle_node_cost`, and a `by_team` map
whose entries contain `cost`, `gpu_hours`, `job_compute_cost`, and
`idle_node_cost`.

GPU-hours accrue from the requested GPUs of running jobs. Busy-node charges
are attributed as job compute cost to the assigned team. Idle-node cost is
attributed to the node's last team, or `shared/unallocated` before first use.
Node billing starts at launch and has a ten-minute minimum.

## Scheduling and accounting decisions

- The scheduler considers only estimates; simulated completion uses
  `actual_minutes`.
- Teams get one dispatch opportunity per round. Each team's jobs are ordered
  by high/normal/low priority and then FIFO. Every configured aging interval
  promotes a waiting job one priority level, up to high.
- High priority does not preempt running jobs.
- A node can host concurrent jobs from only one team. Its assignment is
  released when its final running job and reservations are gone. Reassignment
  assumes an immediate cleanup/reset; no real team data is present.
- A queued job reserves GPUs on a compatible launching node. It remains queued
  until the node is ready.
- Provider capacity errors and failed readiness keep jobs queued. Retries use
  exponential backoff, starting at five minutes and capped at one hour.
- Nodes are selected by best fit; new launches use the smallest node type that
  can satisfy the request. At most ten launching/ready nodes may exist.
- Nodes cost `$1.00`, `$4.50`, and `$8.50` per hour for `gpu-s`, `gpu-m`, and
  `gpu-l`. Billing starts at launch, accrues per second, and has a ten-minute
  minimum. Failed launches are billed too.
- Busy-node cost is job compute cost, allocated to that node's team. Idle cost
  goes to the last team that used the node; before first use it is reported as
  `shared/unallocated`. A minimum-billing adjustment is recorded at launch
  time when a short-lived node is finalized.
- Interruptible nodes are intentionally not used in this simple implementation.

## Trace replay

Run both the priority/aging policy and a FIFO-with-round-robin alternative:

```bash
PYTHONPATH=backend python -m app.replay backend/01a_trace.csv
```

The replay normalizes timestamps to UTC and sorts rows chronologically. It
reports p50/p95 wait, outcomes, GPU-hours, and cost by team and policy. A wait
is submission-to-start; if a job never starts, its wait is submission-to-
terminal time. Failed and cancelled jobs keep their trace outcomes and count
toward wait reporting. Rows with unsupported GPU counts or invalid fields are
rejected and counted in the report. Since the trace has no idempotency key,
each input row receives a unique replay key; duplicate-looking rows are
preserved.

The trace's `actual_minutes` is used as simulated runtime after start.
Successful, failed, and cancelled rows all terminate after that duration.

With the included trace and default settings, 494 rows parse; two requests
(3 GPUs and 16 GPUs) are rejected, leaving 492 replayed jobs. Both policies
use 2,103.70 GPU-hours. Priority/aging costs `$3,223.74`; FIFO costs
`$3,305.23` (about `$81.49` more). Example p50/p95 wait minutes:

| Team | Priority/aging | FIFO |
|---|---:|---:|
| forecast | 0.00 / 12.42 | 0.00 / 20.13 |
| nlp | 5.68 / 26.95 | 5.48 / 17.85 |
| platform | 0.00 / 7.86 | 0.00 / 6.92 |
| speech | 5.80 / 29.00 | 6.07 / 32.04 |
| vision | 44.00 / 149.36 | 46.00 / 149.45 |

This run suggests the priority policy lowers total cost and improves p95 waits
for `forecast`, `speech`, and slightly `vision`, while FIFO gives `nlp` and
`platform` lower p95 waits. Results are deterministic for the same trace,
settings, and random seed; changing the seed can change provider readiness
failures and cost.

## Tests

```bash
PYTHONPATH=backend python -m pytest -q backend/tests
```

The tests cover submission/idempotency/validation, team isolation, sharing,
priority and FIFO order, aging, round-robin fairness, provider failure and
readiness, capacity limits, cancellation/completion, reaping, billing, and
restart recovery.

## Frontend

The React + TypeScript + Vite dashboard lives in `frontend/`. It uses Tailwind
CSS, Axios, React Router, Recharts, and the existing API only.
See the [frontend README](frontend/README.md) for dashboard setup and checks.

Start the backend in one terminal:

```bash
source .venv/bin/activate
uvicorn app.main:app --app-dir backend --reload
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

Open the Vite URL printed in the terminal (normally `http://localhost:5173`).
The Vite `/api` proxy forwards requests to `http://127.0.0.1:8000` and removes
the `/api` prefix, so local development does not require CORS middleware.
Copy `frontend/.env.example` to `frontend/.env.local` to override the backend
proxy target or Swagger URL. For a separately hosted frontend/API, use a
same-origin reverse proxy or configure explicit allowed origins in FastAPI.

Frontend checks:

```bash
cd frontend
npm run build
npm run lint
```

The dashboard derives summary metrics from the job, node, and cost endpoints.
Jobs and nodes refresh every five seconds. The Dashboard's simulation control
calls the existing `/simulator/advance` endpoint; without advancing simulated
time, launching nodes remain launching. The cost page shows team aggregates
for a selected time window. The backend returns no cost time series, so the UI
does not fabricate one.

## Structure

```text
README.md
docs/
  dashboard.png       # Dashboard screenshot
  dashboard_2.png
  costs.png           # Cost reports screenshot
  job.png             # Job management screenshot
  nodes.png           # GPU nodes screenshot
backend/
  README.md
  app/                # FastAPI app, routes, models, and services
  tests/
  requirements.txt
  01a_trace.csv       # Trace replay input
frontend/
  README.md
```

## Scope and limitations

- This is a deterministic single-process simulator, not a production
  multi-worker scheduler. Mutating SQLite requests are serialized locally, but
  this take-home version does not implement distributed locking.
- Scheduling runs on submissions, simulator advances, and startup recovery;
  it does not run a real-time polling worker.
- Schema creation uses SQLAlchemy `create_all`; no migration tool is included.
- Trace replay runs in memory and rejects invalid input rows rather than
  inventing GPU counts. It does not write replay results into the service
  database.

### Interruptible Nodes — Scope Decision

Interruptible nodes were intentionally left out of this implementation to
prioritize the reliability of the core job-broker functionality within the
available development time.

Although interruptible nodes offer approximately 35% lower compute costs, they
introduce additional complexity around provider reclamation, interruption
notifications, job recovery, retries, and execution-state consistency.

Supporting them reliably would require additional mechanisms such as:

- Handling provider reclamation notifications with the specified notice
  period.
- Safely transitioning interrupted jobs back to the queue or marking them as
  failed.
- Preventing duplicate execution during retries.
- Supporting checkpoint and recovery mechanisms for long-running jobs.
- Accurately accounting for costs when nodes are reclaimed.

I prioritized implementing and validating the core scheduling lifecycle, team
isolation, fairness, node management, cost accounting, and restart recovery
first.

Interruptible-node support is therefore considered a future enhancement rather
than a partially implemented feature.

## Development Time & AI Disclosure

### Development Time

- Actual time spent: Approximately 3 hours.
- Work included implementation, testing, debugging, and documentation.
- This represents actual development effort, not elapsed time between
  Git commits or GitHub pushes.

### AI Assistance Disclosure

- GitHub Copilot and ChatGPT were used during development.
- AI tools assisted with implementation, debugging, understanding design
  decisions, and documentation.
- The generated code was reviewed and tested.
- I understand the architecture and implementation and can explain the
  technical decisions.
