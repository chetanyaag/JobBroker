from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job
from app.schemas import JobCreate
from app.services.billing import accrue_all_nodes
from app.services.nodes import NodeManager, record_event
from app.services.scheduler import Scheduler


class JobNotFound(Exception):
    pass


class JobNotCancellable(Exception):
    pass


class JobService:
    def __init__(
        self,
        session: Session,
        node_manager: NodeManager,
        scheduler: Scheduler,
    ) -> None:
        self.session = session
        self.node_manager = node_manager
        self.scheduler = scheduler

    def submit(self, payload: JobCreate, now: datetime) -> tuple[Job, bool]:
        existing = self.session.scalar(
            select(Job).where(Job.idempotency_key == payload.idempotency_key)
        )
        if existing is not None:
            return existing, False

        job = Job(
            team=payload.team.strip(),
            requested_gpus=payload.requested_gpus,
            estimated_minutes=payload.estimated_minutes,
            actual_minutes=payload.estimated_minutes,
            priority=payload.priority,
            status="queued",
            idempotency_key=payload.idempotency_key,
            submitted_at=now,
            simulated_outcome="succeeded",
        )
        self.session.add(job)
        self.session.flush()
        record_event(self.session, job, "submitted", now)
        self.scheduler.schedule(now)
        self.session.flush()
        return job, True

    def cancel(self, job_id: str, now: datetime) -> Job:
        job = self.session.get(Job, job_id)
        if job is None:
            raise JobNotFound(job_id)
        if job.status not in {"queued", "running"}:
            raise JobNotCancellable(f"Job is already {job.status}")

        accrue_all_nodes(self.session, now)
        job.status = "cancelled"
        job.completed_at = now
        self.node_manager.release_job(job, now)
        record_event(self.session, job, "cancelled", now)
        self.scheduler.schedule(now)
        self.session.flush()
        return job

    def get(self, job_id: str) -> Job:
        job = self.session.get(Job, job_id)
        if job is None:
            raise JobNotFound(job_id)
        return job
