from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.time_utils import iso_utc


Priority = Literal["low", "normal", "high"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class JobCreate(BaseModel):
    team: str = Field(min_length=1, max_length=100)
    requested_gpus: Literal[1, 2, 4, 8]
    estimated_minutes: int = Field(gt=0)
    priority: Priority = "normal"
    idempotency_key: str = Field(min_length=1, max_length=200)

    @field_validator("team")
    @classmethod
    def team_must_not_be_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("team must contain non-whitespace characters")
        return normalized


class ApiReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("*", when_used="json")
    def serialize_utc_datetimes(self, value: Any) -> Any:
        return iso_utc(value) if isinstance(value, datetime) else value


class JobRead(ApiReadModel):
    id: str
    team: str
    requested_gpus: int
    estimated_minutes: int
    priority: str
    status: JobStatus
    node_id: str | None
    submitted_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class NodeRead(ApiReadModel):
    id: str
    node_type: str
    total_gpus: int
    allocated_gpus: int
    reserved_gpus: int
    status: str
    assigned_team: str | None
    launched_at: datetime
    ready_at: datetime | None
    idle_since: datetime | None
    hourly_price: float
    interruptible: bool


class JobEventRead(ApiReadModel):
    event_type: str
    timestamp: datetime
    details: str


class JobDetail(JobRead):
    events: list[JobEventRead]


class AdvanceRequest(BaseModel):
    minutes: float = Field(gt=0, le=10080)


class SimulatedTimeRead(ApiReadModel):
    simulated_time: datetime
    processed_events: int


class CostTeamSummary(ApiReadModel):
    cost: float
    gpu_hours: float
    job_compute_cost: float
    idle_node_cost: float


class CostReport(ApiReadModel):
    start_time: datetime
    end_time: datetime
    team_filter: str | None
    total_cost: float
    total_gpu_hours: float
    job_compute_cost: float
    idle_node_cost: float
    by_team: dict[str, CostTeamSummary]
