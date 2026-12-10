from datetime import datetime, timedelta
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job, JobEvent, Node
from app.services.billing import finalize_node_billing
from app.services.provider import FakeCloudProvider


def record_event(
    session: Session, job: Job, event_type: str, at: datetime, **details: object
) -> None:
    session.add(
        JobEvent(
            job_id=job.id,
            event_type=event_type,
            timestamp=at,
            details=json.dumps(details, sort_keys=True),
        )
    )


class NodeManager:
    def __init__(
        self,
        session: Session,
        provider: FakeCloudProvider,
        idle_timeout_minutes: int = 10,
    ) -> None:
        self.session = session
        self.provider = provider
        self.idle_timeout_minutes = idle_timeout_minutes

    def reserve_and_launch(self, job: Job, node_type: str, now: datetime) -> Node:
        node = self.provider.launch_node(self.session, node_type, job.team, now)
        node.reserved_gpus += job.requested_gpus
        job.reserved_node_id = node.id
        job.launch_attempts += 1
        job.next_attempt_at = None
        record_event(
            self.session,
            job,
            "node_launch_requested",
            now,
            node_id=node.id,
            node_type=node_type,
        )
        self.session.flush()
        return node

    def start_job(self, job: Job, node: Node, now: datetime) -> None:
        if node.status != "ready":
            raise ValueError("Jobs can only start on ready nodes")
        if node.assigned_team not in (None, job.team):
            raise ValueError("Node is assigned to a different team")

        if job.reserved_node_id == node.id:
            node.reserved_gpus -= job.requested_gpus
            job.reserved_node_id = None
        node.assigned_team = job.team
        node.last_team = job.team
        node.allocated_gpus += job.requested_gpus
        node.idle_since = None
        job.node_id = node.id
        job.status = "running"
        job.started_at = now
        job.next_attempt_at = None
        record_event(self.session, job, "started", now, node_id=node.id)
        self.session.flush()

    def release_job(self, job: Job, now: datetime) -> None:
        self.session.flush()
        if job.reserved_node_id is not None:
            node = self.session.get(Node, job.reserved_node_id)
            if node is not None:
                node.reserved_gpus = max(0, node.reserved_gpus - job.requested_gpus)
                job.reserved_node_id = None
                if node.reserved_gpus == 0 and node.allocated_gpus == 0:
                    node.assigned_team = None
                    if node.status == "ready":
                        node.idle_since = now

        if job.node_id is None:
            return
        node = self.session.get(Node, job.node_id)
        if node is None:
            return
        node.allocated_gpus = max(0, node.allocated_gpus - job.requested_gpus)
        running = self.session.scalar(
            select(Job.id)
            .where(
                Job.node_id == node.id,
                Job.status == "running",
                Job.id != job.id,
            )
            .limit(1)
        )
        if running is None:
            node.assigned_team = None if node.reserved_gpus == 0 else node.assigned_team
            node.idle_since = now if node.status == "ready" and node.reserved_gpus == 0 else None
        self.session.flush()

    def fail_launching_node(self, node: Node, now: datetime) -> None:
        finalize_node_billing(self.session, node, now)
        node.status = "failed"
        node.terminated_at = now
        node.failed_at = now
        jobs = self.session.scalars(
            select(Job).where(Job.reserved_node_id == node.id, Job.status == "queued")
        ).all()
        for job in jobs:
            node.reserved_gpus = max(0, node.reserved_gpus - job.requested_gpus)
            job.reserved_node_id = None
            retry_minutes = min(
                5 * (2 ** min(max(job.launch_attempts - 1, 0), 4)), 60
            )
            job.next_attempt_at = now + timedelta(minutes=retry_minutes)
            record_event(self.session, job, "node_launch_failed", now, node_id=node.id)
        node.assigned_team = None
        node.idle_since = None
        self.session.flush()

    @staticmethod
    def defer_retry(job: Job, now: datetime) -> None:
        job.launch_attempts += 1
        retry_minutes = min(5 * (2 ** min(job.launch_attempts - 1, 4)), 60)
        job.next_attempt_at = now + timedelta(minutes=retry_minutes)

    def reap_idle_nodes(self, now: datetime) -> list[str]:
        timeout = timedelta(minutes=self.idle_timeout_minutes)
        nodes = self.session.scalars(
            select(Node).where(Node.status == "ready", Node.allocated_gpus == 0)
        ).all()
        terminated: list[str] = []
        for node in nodes:
            if (
                node.reserved_gpus == 0
                and node.idle_since is not None
                and now - node.idle_since > timeout
            ):
                finalize_node_billing(self.session, node, now)
                node.status = "terminated"
                node.terminated_at = now
                node.assigned_team = None
                node.idle_since = None
                terminated.append(node.id)
        self.session.flush()
        return terminated
