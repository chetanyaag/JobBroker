from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CostLedger, Job, Node
from app.services.provider import MIN_BILLABLE_SECONDS


def accrue_node_cost(session: Session, node: Node, until: datetime) -> None:
    if node.status not in {"launching", "ready", "terminating"}:
        return
    start = node.billing_cursor
    seconds = (until - start).total_seconds()
    if seconds <= 0:
        return

    is_busy = node.allocated_gpus > 0
    team = node.assigned_team if is_busy else node.last_team
    gpu_hours = 0.0
    if is_busy:
        running_jobs = session.scalars(
            select(Job).where(Job.node_id == node.id, Job.status == "running")
        ).all()
        gpu_hours = (
            sum(job.requested_gpus for job in running_jobs) * seconds / 3600
        )

    session.add(
        CostLedger(
            node_id=node.id,
            team=team,
            start_time=start,
            end_time=until,
            gpu_hours=gpu_hours,
            cost=node.hourly_price * seconds / 3600,
            cost_type="job" if is_busy else "idle",
            description="Node running" if is_busy else "Node idle or launching",
        )
    )
    node.billing_cursor = until
    session.flush()


def accrue_all_nodes(session: Session, until: datetime) -> None:
    nodes = session.scalars(
        select(Node).where(Node.status.in_(("launching", "ready", "terminating")))
    ).all()
    for node in nodes:
        accrue_node_cost(session, node, until)


def finalize_node_billing(
    session: Session, node: Node, at: datetime
) -> None:
    accrue_node_cost(session, node, at)
    if node.minimum_adjusted:
        return
    lifetime_seconds = max(0.0, (at - node.launched_at).total_seconds())
    top_up_seconds = max(0.0, MIN_BILLABLE_SECONDS - lifetime_seconds)
    if top_up_seconds:
        session.add(
            CostLedger(
                node_id=node.id,
                team=node.last_team,
                start_time=node.launched_at,
                end_time=node.launched_at,
                gpu_hours=0,
                cost=node.hourly_price * top_up_seconds / 3600,
                cost_type="idle",
                description="10-minute minimum billing adjustment",
            )
        )
    node.minimum_adjusted = True
    session.flush()


def build_cost_report(
    session: Session,
    start: datetime,
    end: datetime,
    team_filter: str | None = None,
) -> dict[str, Any]:
    if end < start:
        raise ValueError("end_time must be at or after start_time")

    statement = select(CostLedger)
    if team_filter is not None:
        statement = statement.where(CostLedger.team == team_filter)
    entries = session.scalars(statement).all()

    by_team: dict[str, dict[str, float]] = {}
    for entry in entries:
        if entry.start_time == entry.end_time:
            if not (start <= entry.start_time < end):
                continue
            fraction = 1.0
        else:
            overlap_start = max(start, entry.start_time)
            overlap_end = min(end, entry.end_time)
            overlap = (overlap_end - overlap_start).total_seconds()
            duration = (entry.end_time - entry.start_time).total_seconds()
            if overlap <= 0 or duration <= 0:
                continue
            fraction = overlap / duration

        key = entry.team or "shared/unallocated"
        summary = by_team.setdefault(
            key,
            {"cost": 0.0, "gpu_hours": 0.0, "job_compute_cost": 0.0, "idle_node_cost": 0.0},
        )
        cost = entry.cost * fraction
        gpu_hours = entry.gpu_hours * fraction
        summary["cost"] += cost
        summary["gpu_hours"] += gpu_hours
        if entry.cost_type == "job":
            summary["job_compute_cost"] += cost
        else:
            summary["idle_node_cost"] += cost

    active_statement = select(Node).where(
        Node.status.in_(("launching", "ready", "terminating"))
    )
    if team_filter is not None:
        active_statement = active_statement.where(Node.last_team == team_filter)
    for node in session.scalars(active_statement).all():
        lifetime_seconds = max(
            0.0, (node.billing_cursor - node.launched_at).total_seconds()
        )
        top_up_seconds = max(0.0, MIN_BILLABLE_SECONDS - lifetime_seconds)
        if top_up_seconds == 0 or not (start <= node.launched_at < end):
            continue
        key = node.last_team or "shared/unallocated"
        summary = by_team.setdefault(
            key,
            {"cost": 0.0, "gpu_hours": 0.0, "job_compute_cost": 0.0, "idle_node_cost": 0.0},
        )
        summary["cost"] += node.hourly_price * top_up_seconds / 3600
        summary["idle_node_cost"] += node.hourly_price * top_up_seconds / 3600

    return {
        "start_time": start,
        "end_time": end,
        "team_filter": team_filter,
        "total_cost": sum(item["cost"] for item in by_team.values()),
        "total_gpu_hours": sum(item["gpu_hours"] for item in by_team.values()),
        "job_compute_cost": sum(item["job_compute_cost"] for item in by_team.values()),
        "idle_node_cost": sum(item["idle_node_cost"] for item in by_team.values()),
        "by_team": by_team,
    }
