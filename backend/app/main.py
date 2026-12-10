from contextlib import asynccontextmanager
from datetime import datetime
from typing import AsyncIterator, Iterator

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, settings
from app.database import create_database, initialize_database
from app.models import Job, JobEvent, Node
from app.schemas import (
    AdvanceRequest,
    CostReport,
    JobCreate,
    JobDetail,
    JobRead,
    NodeRead,
    SimulatedTimeRead,
)
from app.services.billing import accrue_all_nodes, build_cost_report
from app.services.clock import SimulatedClock
from app.services.jobs import JobNotCancellable, JobNotFound, JobService
from app.services.nodes import NodeManager
from app.services.provider import FakeCloudProvider
from app.services.scheduler import Scheduler
from app.services.simulator import Simulator
from app.time_utils import utc_naive


def create_app(
    *,
    database_url: str | None = None,
    config: Settings = settings,
    provider: FakeCloudProvider | None = None,
) -> FastAPI:
    target_database = database_url or config.database_url
    engine, session_factory = create_database(target_database)
    clock = SimulatedClock(config.initial_time)
    fake_provider = provider or FakeCloudProvider(
        readiness_failure_probability=config.readiness_failure_probability,
        capacity_failure_probability=config.capacity_failure_probability,
        random_seed=config.random_seed,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        initialize_database(engine)
        with session_factory() as session:
            clock.now(session)
            Simulator(
                session,
                clock,
                fake_provider,
                idle_timeout_minutes=config.idle_timeout_minutes,
                priority_aging_minutes=config.priority_aging_minutes,
            ).process_current_time()
            session.commit()
        yield
        engine.dispose()

    application = FastAPI(
        title="Shared GPU Job Broker",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.engine = engine
    application.state.session_factory = session_factory
    application.state.clock = clock
    application.state.provider = fake_provider
    application.state.config = config

    def get_session(request: Request) -> Iterator[Session]:
        session_factory: sessionmaker[Session] = request.app.state.session_factory
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def make_services(session: Session) -> tuple[NodeManager, Scheduler]:
        node_manager = NodeManager(
            session,
            fake_provider,
            idle_timeout_minutes=config.idle_timeout_minutes,
        )
        scheduler = Scheduler(
            session,
            node_manager,
            priority_aging_minutes=config.priority_aging_minutes,
        )
        return node_manager, scheduler

    def acquire_write_lock(session: Session) -> None:
        if session.get_bind().dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")

    @application.exception_handler(JobNotFound)
    async def job_not_found(_: Request, error: JobNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"detail": f"Job {error} was not found"},
        )

    @application.exception_handler(JobNotCancellable)
    async def job_not_cancellable(
        _: Request, error: JobNotCancellable
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(error)})

    @application.post("/jobs", response_model=JobRead)
    def submit_job(payload: JobCreate, session: Session = Depends(get_session)) -> Job:
        acquire_write_lock(session)
        now = clock.now(session)
        node_manager, scheduler = make_services(session)
        job_service = JobService(session, node_manager, scheduler)
        try:
            job, created = job_service.submit(payload, now)
            session.commit()
            if not created:
                session.refresh(job)
            return job
        except IntegrityError:
            session.rollback()
            existing = session.scalar(
                select(Job).where(Job.idempotency_key == payload.idempotency_key)
            )
            if existing is None:
                raise
            return existing

    @application.get("/jobs", response_model=list[JobRead])
    def list_jobs(session: Session = Depends(get_session)) -> list[Job]:
        return list(
            session.scalars(
                select(Job).order_by(Job.submitted_at, Job.id)
            ).all()
        )

    @application.get("/jobs/{job_id}", response_model=JobDetail)
    def get_job(job_id: str, session: Session = Depends(get_session)) -> JobDetail:
        job = JobService(session, *make_services(session)).get(job_id)
        events = session.scalars(
            select(JobEvent)
            .where(JobEvent.job_id == job_id)
            .order_by(JobEvent.timestamp, JobEvent.id)
        ).all()
        return JobDetail.model_validate({**job.__dict__, "events": events})

    @application.post("/jobs/{job_id}/cancel", response_model=JobRead)
    def cancel_job(job_id: str, session: Session = Depends(get_session)) -> Job:
        acquire_write_lock(session)
        now = clock.now(session)
        job_service = JobService(session, *make_services(session))
        job = job_service.cancel(job_id, now)
        session.commit()
        return job

    @application.get("/queue", response_model=list[JobRead])
    def get_queue(session: Session = Depends(get_session)) -> list[Job]:
        return list(
            session.scalars(
                select(Job)
                .where(Job.status == "queued")
                .order_by(Job.submitted_at, Job.id)
            ).all()
        )

    @application.get("/nodes", response_model=list[NodeRead])
    def list_nodes(session: Session = Depends(get_session)) -> list[Node]:
        return list(
            session.scalars(select(Node).order_by(Node.launched_at, Node.id)).all()
        )

    @application.get("/cost", response_model=CostReport)
    def get_cost(
        start_time: datetime | None = Query(default=None),
        end_time: datetime | None = Query(default=None),
        team: str | None = Query(default=None),
        session: Session = Depends(get_session),
    ) -> dict[str, object]:
        acquire_write_lock(session)
        now = clock.now(session)
        end = utc_naive(end_time) if end_time is not None else now
        start = (
            utc_naive(start_time)
            if start_time is not None
            else datetime.min
        )
        if end < start:
            raise HTTPException(status_code=422, detail="end_time must be after start_time")
        accrue_all_nodes(session, now)
        report = build_cost_report(session, start, end, team)
        session.commit()
        return report

    @application.post("/simulator/advance", response_model=SimulatedTimeRead)
    def advance_simulator(
        payload: AdvanceRequest, session: Session = Depends(get_session)
    ) -> SimulatedTimeRead:
        acquire_write_lock(session)
        simulator = Simulator(
            session,
            clock,
            fake_provider,
            idle_timeout_minutes=config.idle_timeout_minutes,
            priority_aging_minutes=config.priority_aging_minutes,
        )
        simulated_time, processed = simulator.advance(payload.minutes)
        session.commit()
        return SimulatedTimeRead(
            simulated_time=simulated_time,
            processed_events=processed,
        )

    return application


app = create_app()
