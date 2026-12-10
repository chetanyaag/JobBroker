from dataclasses import dataclass
import os
from datetime import datetime, timezone


def _initial_time() -> datetime:
    value = os.getenv("SIMULATED_START_TIME", "2025-03-03T00:00:00Z")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./broker.db")
    idle_timeout_minutes: int = int(os.getenv("IDLE_TIMEOUT_MINUTES", "10"))
    priority_aging_minutes: int = int(os.getenv("PRIORITY_AGING_MINUTES", "60"))
    readiness_failure_probability: float = float(
        os.getenv("READINESS_FAILURE_PROBABILITY", "0.03")
    )
    capacity_failure_probability: float = float(
        os.getenv("CAPACITY_FAILURE_PROBABILITY", "0")
    )
    random_seed: int = int(os.getenv("PROVIDER_RANDOM_SEED", "7"))
    initial_time: datetime = _initial_time()

    def __post_init__(self) -> None:
        if self.idle_timeout_minutes <= 0:
            raise ValueError("idle_timeout_minutes must be positive")
        if self.priority_aging_minutes <= 0:
            raise ValueError("priority_aging_minutes must be positive")
        for name, probability in (
            ("readiness_failure_probability", self.readiness_failure_probability),
            ("capacity_failure_probability", self.capacity_failure_probability),
        ):
            if not 0 <= probability <= 1:
                raise ValueError(f"{name} must be between 0 and 1")


settings = Settings()
