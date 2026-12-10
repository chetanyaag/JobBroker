from datetime import datetime, timedelta
import random

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Node, new_id


class CapacityUnavailable(Exception):
    """Raised when the simulated provider cannot launch another node."""


NODE_TYPES: dict[str, tuple[int, float]] = {
    "gpu-s": (1, 1.00),
    "gpu-m": (4, 4.50),
    "gpu-l": (8, 8.50),
}
MAX_ALIVE_NODES = 10
MIN_BILLABLE_SECONDS = 600


class FakeCloudProvider:
    def __init__(
        self,
        *,
        readiness_failure_probability: float = 0.03,
        capacity_failure_probability: float = 0,
        random_seed: int = 7,
        readiness_delay_minutes: float | None = None,
        capacity_failures: int = 0,
    ) -> None:
        if not 0 <= readiness_failure_probability <= 1:
            raise ValueError("readiness_failure_probability must be between 0 and 1")
        if not 0 <= capacity_failure_probability <= 1:
            raise ValueError("capacity_failure_probability must be between 0 and 1")
        if readiness_delay_minutes is not None and readiness_delay_minutes <= 0:
            raise ValueError("readiness_delay_minutes must be positive")
        if capacity_failures < 0:
            raise ValueError("capacity_failures cannot be negative")
        self.readiness_failure_probability = readiness_failure_probability
        self.capacity_failure_probability = capacity_failure_probability
        self.readiness_delay_minutes = readiness_delay_minutes
        self.capacity_failures = capacity_failures
        self._random = random.Random(random_seed)

    def launch_node(
        self, session: Session, node_type: str, team: str, now: datetime
    ) -> Node:
        if node_type not in NODE_TYPES:
            raise ValueError(f"Unknown node type: {node_type}")

        alive_count = session.scalar(
            select(func.count()).select_from(Node).where(
                Node.status.in_(("launching", "ready", "terminating"))
            )
        )
        if alive_count is not None and alive_count >= MAX_ALIVE_NODES:
            raise CapacityUnavailable("Maximum alive node count reached")
        if self.capacity_failures > 0:
            self.capacity_failures -= 1
            raise CapacityUnavailable("Injected provider capacity outage")
        if self._random.random() < self.capacity_failure_probability:
            raise CapacityUnavailable("Provider capacity is temporarily unavailable")

        total_gpus, hourly_price = NODE_TYPES[node_type]
        fails_readiness = (
            self._random.random() < self.readiness_failure_probability
        )
        delay = self.readiness_delay_minutes
        if delay is None:
            delay = self._random.uniform(4, 8)

        node = Node(
            id=new_id(),
            node_type=node_type,
            total_gpus=total_gpus,
            allocated_gpus=0,
            reserved_gpus=0,
            status="launching",
            assigned_team=team,
            launched_at=now,
            ready_at=None if fails_readiness else now + timedelta(minutes=delay),
            failed_at=now + timedelta(minutes=15) if fails_readiness else None,
            idle_since=None,
            billing_cursor=now,
            hourly_price=hourly_price,
            interruptible=False,
            readiness_will_fail=fails_readiness,
        )
        session.add(node)
        session.flush()
        return node
