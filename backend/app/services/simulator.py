from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job, Node
from app.services.billing import accrue_all_nodes
from app.services.clock import SimulatedClock
from app.services.nodes import NodeManager, record_event
from app.services.provider import FakeCloudProvider
from app.services.scheduler import Scheduler


class Simulator:
    def __init__(
        self,
        session: Session,
        clock: SimulatedClock,
        provider: FakeCloudProvider,
        *,
        idle_timeout_minutes: int = 10,
        priority_aging_minutes: int = 60,
        priority_order: bool = True,
    ) -> None:
        self.session = session
        self.clock = clock
        self.now = clock.now(session)
        self.node_manager = NodeManager(
            session, provider, idle_timeout_minutes=idle_timeout_minutes
        )
        self.scheduler = Scheduler(
            session,
            self.node_manager,
            priority_aging_minutes=priority_aging_minutes,
            priority_order=priority_order,
        )

    def advance(self, minutes: float) -> tuple[datetime, int]:
        current = self.clock.now(self.session)
        target = current + timedelta(minutes=minutes)
        processed = 0
        self.scheduler.schedule(current)
        processed += self._process_at(current)

        while current < target:
            next_time = self._next_event(current, target)
            if next_time is None:
                accrue_all_nodes(self.session, target)
                current = target
                self.clock.set(self.session, current)
                break

            accrue_all_nodes(self.session, next_time)
            current = next_time
            self.clock.set(self.session, current)
            processed += self._process_at(current)

        if current == target:
            accrue_all_nodes(self.session, target)
            self.scheduler.schedule(target)
        self.session.flush()
        return target, processed

    def process_current_time(self) -> int:
        now = self.clock.now(self.session)
        self.scheduler.schedule(now)
        return self._process_at(now)

    def _next_event(self, current: datetime, target: datetime) -> datetime | None:
        candidates: list[datetime] = []
        for node in self.session.scalars(
            select(Node).where(Node.status == "launching")
        ).all():
            event_time = node.failed_at if node.readiness_will_fail else node.ready_at
            if event_time is not None and current < event_time <= target:
                candidates.append(event_time)

        for job in self.session.scalars(
            select(Job).where(Job.status == "running")
        ).all():
            completion = job.started_at + timedelta(minutes=job.actual_minutes)
            if current < completion <= target:
                candidates.append(completion)

        for job in self.session.scalars(
            select(Job).where(Job.status == "queued", Job.next_attempt_at.is_not(None))
        ).all():
            if current < job.next_attempt_at <= target:
                candidates.append(job.next_attempt_at)

        idle_edge = timedelta(minutes=self.node_manager.idle_timeout_minutes)
        for node in self.session.scalars(
            select(Node).where(Node.status == "ready", Node.idle_since.is_not(None))
        ).all():
            reap_time = node.idle_since + idle_edge + timedelta(microseconds=1)
            if current < reap_time <= target:
                candidates.append(reap_time)
        return min(candidates) if candidates else None

    def _process_at(self, now: datetime) -> int:
        processed = 0
        launching_nodes = self.session.scalars(
            select(Node).where(Node.status == "launching")
        ).all()
        for node in launching_nodes:
            if node.readiness_will_fail and node.failed_at is not None and node.failed_at <= now:
                self.node_manager.fail_launching_node(node, node.failed_at)
                processed += 1
            elif node.ready_at is not None and node.ready_at <= now:
                node.status = "ready"
                if node.allocated_gpus == 0 and node.reserved_gpus == 0:
                    node.idle_since = now
                processed += 1

        accrue_all_nodes(self.session, now)
        running_jobs = self.session.scalars(
            select(Job).where(Job.status == "running")
        ).all()
        for job in running_jobs:
            completion = job.started_at + timedelta(minutes=job.actual_minutes)
            if completion <= now:
                job.status = job.simulated_outcome
                job.completed_at = completion
                self.node_manager.release_job(job, completion)
                record_event(
                    self.session,
                    job,
                    job.status,
                    completion,
                    simulated=True,
                )
                processed += 1

        self.session.flush()
        self.scheduler.schedule(now)
        immediate_jobs = self.session.scalars(
            select(Job).where(
                Job.status == "running",
                Job.actual_minutes == 0,
                Job.started_at <= now,
            )
        ).all()
        for job in immediate_jobs:
            job.status = job.simulated_outcome
            job.completed_at = now
            self.node_manager.release_job(job, now)
            record_event(self.session, job, job.status, now, simulated=True)
            processed += 1
        if immediate_jobs:
            self.scheduler.schedule(now)
        terminated = self.node_manager.reap_idle_nodes(now)
        processed += len(terminated)
        if terminated:
            self.scheduler.schedule(now)
        self.session.flush()
        return processed
