import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.config import settings
from app.database import create_database, initialize_database
from app.models import Job
from app.schemas import JobCreate
from app.services.billing import accrue_all_nodes, build_cost_report
from app.services.clock import SimulatedClock
from app.services.jobs import JobService
from app.services.nodes import NodeManager
from app.services.provider import FakeCloudProvider
from app.services.scheduler import Scheduler
from app.services.simulator import Simulator
from app.time_utils import utc_naive


VALID_GPUS = {1, 2, 4, 8}
VALID_PRIORITIES = {"low", "normal", "high"}
VALID_OUTCOMES = {"succeeded", "failed", "cancelled"}


def _read_trace(path: Path) -> tuple[list[dict[str, str]], int]:
    with path.open(newline="", encoding="utf-8") as trace_file:
        rows = list(csv.DictReader(trace_file))
    for row in rows:
        row["_timestamp"] = utc_naive(
            datetime.fromisoformat(row["submitted_at"].replace("Z", "+00:00"))
        ).isoformat()
    rows.sort(key=lambda row: row["_timestamp"])
    return rows, len(rows)


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def _run_policy(
    rows: list[dict[str, str]],
    *,
    priority_order: bool,
    priority_aging_minutes: int,
    idle_timeout_minutes: int,
    seed: int,
) -> dict[str, object]:
    valid_rows: list[tuple[int, dict[str, str]]] = []
    rejected_rows = 0
    for row_number, row in enumerate(rows, start=2):
        try:
            team = row["team"].strip()
            gpus = int(row["gpus"])
            estimated_minutes = int(row["estimated_minutes"])
            actual_minutes = int(row["actual_minutes"])
            priority = row["priority"]
            outcome = row["outcome"]
        except (KeyError, ValueError):
            rejected_rows += 1
            continue
        if (
            gpus not in VALID_GPUS
            or estimated_minutes <= 0
            or actual_minutes < 0
            or not team
            or priority not in VALID_PRIORITIES
            or outcome not in VALID_OUTCOMES
        ):
            rejected_rows += 1
            continue
        valid_rows.append((row_number, row))

    if not valid_rows:
        return {
            "policy": "round_robin_priority_aging" if priority_order else "round_robin_fifo",
            "total_jobs": 0,
            "rejected_invalid_rows": rejected_rows,
            "total_cost": 0.0,
            "total_gpu_hours": 0.0,
            "job_compute_cost": 0.0,
            "idle_node_cost": 0.0,
            "cost_by_team": {},
            "wait_by_team": {},
        }

    start = datetime.fromisoformat(rows[0]["_timestamp"])
    config = replace(
        settings,
        initial_time=start,
        idle_timeout_minutes=idle_timeout_minutes,
        priority_aging_minutes=priority_aging_minutes,
        readiness_failure_probability=0.03,
        capacity_failure_probability=0,
        random_seed=seed,
    )
    engine, session_factory = create_database("sqlite:///:memory:")
    initialize_database(engine)
    clock = SimulatedClock(start)
    provider = FakeCloudProvider(
        readiness_failure_probability=config.readiness_failure_probability,
        capacity_failure_probability=config.capacity_failure_probability,
        random_seed=config.random_seed,
    )

    with session_factory() as session:
        clock.now(session)
        node_manager = NodeManager(
            session, provider, idle_timeout_minutes=idle_timeout_minutes
        )
        scheduler = Scheduler(
            session,
            node_manager,
            priority_aging_minutes=priority_aging_minutes,
            priority_order=priority_order,
        )
        service = JobService(session, node_manager, scheduler)
        simulator = Simulator(
            session,
            clock,
            provider,
            idle_timeout_minutes=idle_timeout_minutes,
            priority_aging_minutes=priority_aging_minutes,
            priority_order=priority_order,
        )

        for row_number, row in valid_rows:
            submitted_at = datetime.fromisoformat(row["_timestamp"])
            now = clock.now(session)
            if submitted_at > now:
                simulator.advance((submitted_at - now).total_seconds() / 60)
            job, _ = service.submit(
                JobCreate(
                    team=row["team"].strip(),
                    requested_gpus=int(row["gpus"]),
                    estimated_minutes=int(row["estimated_minutes"]),
                    priority=row["priority"],
                    idempotency_key=f"trace-row-{row_number:06d}",
                ),
                submitted_at,
            )
            job.actual_minutes = int(row["actual_minutes"])
            job.simulated_outcome = row["outcome"]

        session.flush()
        last_submission = max(
            datetime.fromisoformat(row["_timestamp"]) for _, row in valid_rows
        )
        stall_minutes = 0
        while True:
            active_count = session.scalar(
                select(Job.id).where(Job.status.in_(("queued", "running"))).limit(1)
            )
            if active_count is None:
                break
            before = session.scalar(
                select(Job.status).where(Job.id == active_count)
            )
            simulator.advance(60)
            after = session.scalar(select(Job.status).where(Job.id == active_count))
            if before == after:
                stall_minutes += 60
            else:
                stall_minutes = 0
            if stall_minutes > 30 * 24 * 60:
                raise RuntimeError("Trace replay made no progress for 30 simulated days")

        end = clock.now(session)
        if end < last_submission:
            end = last_submission
        simulator.advance(idle_timeout_minutes + 1)
        end = clock.now(session)
        accrue_all_nodes(session, end)
        report = build_cost_report(session, start, end)
        jobs = session.scalars(select(Job)).all()

        wait_by_team: dict[str, list[float]] = defaultdict(list)
        outcomes_by_team: dict[str, dict[str, int]] = defaultdict(
            lambda: defaultdict(int)
        )
        for job in jobs:
            wait_end = job.started_at or job.completed_at
            if wait_end is not None:
                wait_by_team[job.team].append(
                    max(0.0, (wait_end - job.submitted_at).total_seconds() / 60)
                )
            outcomes_by_team[job.team][job.status] += 1

        wait_summary = {}
        for team, waits in sorted(wait_by_team.items()):
            wait_summary[team] = {
                "jobs": len(waits),
                "p50_wait_minutes": _percentile(waits, 0.50),
                "p95_wait_minutes": _percentile(waits, 0.95),
                "average_wait_minutes": statistics.fmean(waits),
                "outcomes": dict(outcomes_by_team[team]),
            }

        result = {
            "policy": "round_robin_priority_aging" if priority_order else "round_robin_fifo",
            "total_jobs": len(jobs),
            "rejected_invalid_rows": rejected_rows,
            "simulated_end_time": end.isoformat() + "Z",
            "total_cost": report["total_cost"],
            "total_gpu_hours": report["total_gpu_hours"],
            "job_compute_cost": report["job_compute_cost"],
            "idle_node_cost": report["idle_node_cost"],
            "cost_by_team": report["by_team"],
            "wait_by_team": wait_summary,
        }
    engine.dispose()
    return result


def replay_trace(
    path: Path,
    *,
    priority_aging_minutes: int = 60,
    idle_timeout_minutes: int = 10,
    seed: int = 7,
) -> dict[str, object]:
    rows, _ = _read_trace(path)
    if not rows:
        raise ValueError("Trace file contains no job rows")
    fair = _run_policy(
        rows,
        priority_order=True,
        priority_aging_minutes=priority_aging_minutes,
        idle_timeout_minutes=idle_timeout_minutes,
        seed=seed,
    )
    fifo = _run_policy(
        rows,
        priority_order=False,
        priority_aging_minutes=priority_aging_minutes,
        idle_timeout_minutes=idle_timeout_minutes,
        seed=seed,
    )
    p95_differences = {
        team: (
            fifo["wait_by_team"][team]["p95_wait_minutes"]
            - fair["wait_by_team"][team]["p95_wait_minutes"]
        )
        for team in fair["wait_by_team"]
        if team in fifo["wait_by_team"]
    }
    return {
        "comparison": {
            "priority_vs_fifo": {
                "priority": fair,
                "fifo": fifo,
                "fifo_minus_priority": {
                    "total_cost": fifo["total_cost"] - fair["total_cost"],
                    "p95_wait_minutes_by_team": p95_differences,
                },
            }
        }
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay the synthetic job trace")
    parser.add_argument("trace", type=Path, help="Path to 01a_trace.csv")
    parser.add_argument("--aging-minutes", type=int, default=60)
    parser.add_argument("--idle-timeout-minutes", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    print(
        json.dumps(
            replay_trace(
                args.trace,
                priority_aging_minutes=args.aging_minutes,
                idle_timeout_minutes=args.idle_timeout_minutes,
                seed=args.seed,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
