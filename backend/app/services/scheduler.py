from collections import defaultdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting, Job, Node
from app.services.nodes import NodeManager, record_event
from app.services.provider import CapacityUnavailable, NODE_TYPES


PRIORITY_RANK = {"low": 0, "normal": 1, "high": 2}


class Scheduler:
    CURSOR_KEY = "scheduler_cursor"

    def __init__(
        self,
        session: Session,
        node_manager: NodeManager,
        priority_aging_minutes: int = 60,
        priority_order: bool = True,
    ) -> None:
        self.session = session
        self.node_manager = node_manager
        self.priority_aging_minutes = max(1, priority_aging_minutes)
        self.priority_order = priority_order

    def schedule(self, now: datetime) -> int:
        dispatches = 0
        while True:
            by_team = self._eligible_jobs_by_team(now)
            if not by_team:
                break

            teams = self._rotated_teams(sorted(by_team))
            round_progress = False
            for team in teams:
                job = by_team[team][0]
                if self._dispatch(job, now):
                    dispatches += 1
                    round_progress = True
                    self._set_cursor(team)
            if not round_progress:
                break
        self.session.flush()
        return dispatches

    def _eligible_jobs_by_team(self, now: datetime) -> dict[str, list[Job]]:
        jobs = self.session.scalars(
            select(Job).where(
                Job.status == "queued",
                (Job.next_attempt_at.is_(None)) | (Job.next_attempt_at <= now),
            )
        ).all()
        by_team: dict[str, list[Job]] = defaultdict(list)
        for job in jobs:
            if job.reserved_node_id is not None:
                reserved_node = self.session.get(Node, job.reserved_node_id)
                if reserved_node is not None and reserved_node.status == "launching":
                    continue
            by_team[job.team].append(job)

        for team_jobs in by_team.values():
            team_jobs.sort(key=lambda job: self._queue_key(job, now))
        return by_team

    def _queue_key(self, job: Job, now: datetime) -> tuple[int, datetime, str]:
        age_minutes = max(0.0, (now - job.submitted_at).total_seconds() / 60)
        aging_steps = int(age_minutes // self.priority_aging_minutes)
        effective_rank = (
            min(2, PRIORITY_RANK[job.priority] + aging_steps)
            if self.priority_order
            else 0
        )
        return (-effective_rank, job.submitted_at, job.idempotency_key)

    def _rotated_teams(self, teams: list[str]) -> list[str]:
        setting = self.session.get(AppSetting, self.CURSOR_KEY)
        if setting is None or setting.value not in teams:
            return teams
        start = (teams.index(setting.value) + 1) % len(teams)
        return teams[start:] + teams[:start]

    def _set_cursor(self, team: str) -> None:
        setting = self.session.get(AppSetting, self.CURSOR_KEY)
        if setting is None:
            self.session.add(AppSetting(key=self.CURSOR_KEY, value=team))
        else:
            setting.value = team
        self.session.flush()

    def _dispatch(self, job: Job, now: datetime) -> bool:
        if job.reserved_node_id is not None:
            reserved_node = self.session.get(Node, job.reserved_node_id)
            if reserved_node is not None and reserved_node.status == "ready":
                self.node_manager.start_job(job, reserved_node, now)
                return True

        nodes = self.session.scalars(
            select(Node).where(Node.status.in_(("ready", "launching")))
        ).all()
        compatible = [
            node
            for node in nodes
            if node.assigned_team in (None, job.team)
            and node.total_gpus - node.allocated_gpus - node.reserved_gpus
            >= job.requested_gpus
        ]

        ready_nodes = [node for node in compatible if node.status == "ready"]
        if ready_nodes:
            node = min(
                ready_nodes,
                key=lambda item: (
                    item.total_gpus
                    - item.allocated_gpus
                    - item.reserved_gpus
                    - job.requested_gpus,
                    item.launched_at,
                    item.id,
                ),
            )
            self.node_manager.start_job(job, node, now)
            return True

        launching_nodes = [node for node in compatible if node.status == "launching"]
        if launching_nodes:
            node = min(
                launching_nodes,
                key=lambda item: (
                    item.total_gpus - item.reserved_gpus - job.requested_gpus,
                    item.launched_at,
                    item.id,
                ),
            )
            node.reserved_gpus += job.requested_gpus
            job.reserved_node_id = node.id
            record_event(
                self.session,
                job,
                "node_reserved",
                now,
                node_id=node.id,
            )
            self.session.flush()
            return True

        alive_count = sum(1 for node in nodes if node.status in {"ready", "launching"})
        if alive_count >= 10:
            return False
        node_type = self._smallest_node_type(job.requested_gpus)
        try:
            self.node_manager.reserve_and_launch(job, node_type, now)
        except CapacityUnavailable as error:
            self.node_manager.defer_retry(job, now)
            record_event(
                self.session,
                job,
                "capacity_unavailable",
                now,
                retry_at=job.next_attempt_at.isoformat(),
                message=str(error),
            )
            self.session.flush()
            return False
        return True

    @staticmethod
    def _smallest_node_type(requested_gpus: int) -> str:
        for node_type, (total_gpus, _) in NODE_TYPES.items():
            if total_gpus >= requested_gpus:
                return node_type
        raise ValueError(f"No node type can provide {requested_gpus} GPUs")
