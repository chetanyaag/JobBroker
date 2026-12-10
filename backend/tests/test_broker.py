from datetime import timedelta

from sqlalchemy import select

from app.models import Job, JobEvent, Node
from app.replay import replay_trace
from app.services.nodes import NodeManager
from app.services.scheduler import Scheduler


def submit(client, *, team="vision", gpus=1, key="key", estimate=30, priority="normal"):
    return client.post(
        "/jobs",
        json={
            "team": team,
            "requested_gpus": gpus,
            "estimated_minutes": estimate,
            "priority": priority,
            "idempotency_key": key,
        },
    )


def test_submission_idempotency_and_validation(broker):
    client, _ = broker
    first = submit(client)
    duplicate = submit(client)

    assert first.status_code == 200
    assert duplicate.status_code == 200
    assert first.json()["submitted_at"].endswith("Z")
    assert first.json()["id"] == duplicate.json()["id"]
    assert len(client.get("/jobs").json()) == 1
    assert submit(client, gpus=3, key="bad-gpu").status_code == 422


def test_same_team_jobs_share_node_only_after_ready(broker):
    client, _ = broker
    first = submit(client, gpus=2, key="a")
    second = submit(client, gpus=2, key="b")

    assert first.json()["status"] == "queued"
    assert second.json()["status"] == "queued"
    node = client.get("/nodes").json()[0]
    assert node["status"] == "launching"
    assert node["node_type"] == "gpu-m"
    assert node["reserved_gpus"] == 4

    client.post("/simulator/advance", json={"minutes": 4})
    first_job = client.get(f"/jobs/{first.json()['id']}").json()
    second_job = client.get(f"/jobs/{second.json()['id']}").json()
    assert first_job["status"] == second_job["status"] == "running"
    assert first_job["node_id"] == second_job["node_id"]


def test_different_teams_never_share_a_node(broker):
    client, _ = broker
    first = submit(client, team="vision", key="vision")
    second = submit(client, team="speech", key="speech")
    client.post("/simulator/advance", json={"minutes": 4})

    first_job = client.get(f"/jobs/{first.json()['id']}").json()
    second_job = client.get(f"/jobs/{second.json()['id']}").json()
    assert first_job["node_id"] != second_job["node_id"]
    nodes = {node["id"]: node for node in client.get("/nodes").json()}
    assert nodes[first_job["node_id"]]["assigned_team"] == "vision"
    assert nodes[second_job["node_id"]]["assigned_team"] == "speech"


def test_capacity_failure_keeps_job_queued_and_retries(broker):
    client, application = broker
    application.state.provider.capacity_failures = 1
    response = submit(client)

    assert response.json()["status"] == "queued"
    job = client.get(f"/jobs/{response.json()['id']}").json()
    assert job["node_id"] is None
    client.post("/simulator/advance", json={"minutes": 5})
    assert len(client.get("/nodes").json()) == 1


def test_readiness_delay_and_failure(broker):
    client, application = broker
    application.state.provider.readiness_delay_minutes = 4
    response = submit(client, key="delayed")
    client.post("/simulator/advance", json={"minutes": 3})
    assert client.get(f"/jobs/{response.json()['id']}").json()["status"] == "queued"
    client.post("/simulator/advance", json={"minutes": 1})
    assert client.get(f"/jobs/{response.json()['id']}").json()["status"] == "running"

    application.state.provider.readiness_failure_probability = 1
    failed_response = submit(client, team="other", key="failure")
    client.post("/simulator/advance", json={"minutes": 15})
    failed_job = client.get(f"/jobs/{failed_response.json()['id']}").json()
    assert failed_job["status"] == "queued"
    nodes = client.get("/nodes").json()
    assert any(node["status"] == "failed" for node in nodes)


def test_maximum_ten_alive_nodes_leaves_next_job_queued(broker):
    client, application = broker
    for index in range(11):
        response = submit(
            client,
            team=f"team-{index}",
            key=f"team-{index}",
        )
        assert response.status_code == 200
    nodes = client.get("/nodes").json()
    assert sum(node["status"] in {"launching", "ready"} for node in nodes) == 10
    with application.state.session_factory() as session:
        jobs = session.scalars(select(Job)).all()
        assert sum(job.reserved_node_id is not None for job in jobs) == 10
        assert sum(job.reserved_node_id is None for job in jobs) == 1


def test_completion_cancellation_and_idle_reaper(broker):
    client, _ = broker
    completed = submit(client, gpus=2, key="complete", estimate=1)
    client.post("/simulator/advance", json={"minutes": 4})
    client.post("/simulator/advance", json={"minutes": 1})
    assert client.get(f"/jobs/{completed.json()['id']}").json()["status"] == "succeeded"
    node = client.get("/nodes").json()[0]
    assert node["allocated_gpus"] == 0

    queued = submit(client, team="other", key="queued-cancel")
    cancelled = client.post(f"/jobs/{queued.json()['id']}/cancel")
    assert cancelled.json()["status"] == "cancelled"

    running = submit(client, team="vision", key="running-cancel", estimate=30)
    client.post("/simulator/advance", json={"minutes": 4})
    assert client.get(f"/jobs/{running.json()['id']}").json()["status"] == "running"
    assert client.post(f"/jobs/{running.json()['id']}/cancel").json()["status"] == "cancelled"
    client.post("/simulator/advance", json={"minutes": 3})
    assert any(node["status"] == "terminated" for node in client.get("/nodes").json())


def test_simulated_failure_is_recorded_and_releases_capacity(broker):
    client, application = broker
    response = submit(client, key="simulated-failure", estimate=1)
    with application.state.session_factory() as session:
        job = session.get(Job, response.json()["id"])
        job.simulated_outcome = "failed"
        session.commit()

    client.post("/simulator/advance", json={"minutes": 5})
    result = client.get(f"/jobs/{response.json()['id']}").json()
    assert result["status"] == "failed"
    node = client.get("/nodes").json()[0]
    assert node["allocated_gpus"] == 0
    assert any(event["event_type"] == "failed" for event in result["events"])


def test_zero_minute_trace_job_completes_immediately(broker):
    client, application = broker
    response = submit(client, key="instant")
    with application.state.session_factory() as session:
        job = session.get(Job, response.json()["id"])
        job.actual_minutes = 0
        session.commit()

    client.post("/simulator/advance", json={"minutes": 4})
    assert client.get(f"/jobs/{response.json()['id']}").json()["status"] == "succeeded"


def test_cost_includes_idle_time_and_ten_minute_minimum(broker):
    client, _ = broker
    submit(client, key="bill", estimate=1)
    client.post("/simulator/advance", json={"minutes": 6.1})
    report = client.get(
        "/cost",
        params={
            "start_time": "2025-03-03T00:00:00",
            "end_time": "2025-03-03T00:20:00",
        },
    ).json()

    assert abs(report["total_cost"] - (10 / 60)) < 0.0001
    assert report["idle_node_cost"] > 0
    assert report["total_gpu_hours"] > 0


def test_priority_fifo_aging_and_round_robin_order(broker):
    _, application = broker
    session_factory = application.state.session_factory
    with session_factory() as session:
        now = application.state.clock.now(session)
        node_manager = NodeManager(session, application.state.provider)
        scheduler = Scheduler(session, node_manager, priority_aging_minutes=10)
        jobs = [
            Job(
                team="alpha",
                requested_gpus=1,
                estimated_minutes=10,
                actual_minutes=10,
                priority="normal",
                status="queued",
                idempotency_key="fifo-old",
                submitted_at=now - timedelta(minutes=2),
            ),
            Job(
                team="alpha",
                requested_gpus=1,
                estimated_minutes=10,
                actual_minutes=10,
                priority="normal",
                status="queued",
                idempotency_key="fifo-new",
                submitted_at=now - timedelta(minutes=1),
            ),
            Job(
                team="alpha",
                requested_gpus=1,
                estimated_minutes=10,
                actual_minutes=10,
                priority="low",
                status="queued",
                idempotency_key="aged-low",
                submitted_at=now - timedelta(minutes=30),
            ),
            Job(
                team="beta",
                requested_gpus=1,
                estimated_minutes=10,
                actual_minutes=10,
                priority="high",
                status="queued",
                idempotency_key="beta-high",
                submitted_at=now,
            ),
        ]
        session.add_all(jobs)
        session.flush()
        ordered = scheduler._eligible_jobs_by_team(now)
        assert [job.idempotency_key for job in ordered["alpha"]] == [
            "aged-low",
            "fifo-old",
            "fifo-new",
        ]
        assert scheduler._rotated_teams(["alpha", "beta"]) == ["alpha", "beta"]
        scheduler._set_cursor("alpha")
        assert scheduler._rotated_teams(["alpha", "beta"]) == ["beta", "alpha"]


def test_priority_and_fifo_dispatch_order(broker):
    _, application = broker
    with application.state.session_factory() as session:
        now = application.state.clock.now(session)
        node = Node(
            node_type="gpu-l",
            total_gpus=8,
            allocated_gpus=0,
            reserved_gpus=0,
            status="ready",
            assigned_team="alpha",
            last_team="alpha",
            launched_at=now - timedelta(minutes=5),
            ready_at=now,
            idle_since=now,
            billing_cursor=now,
            hourly_price=8.5,
            interruptible=False,
        )
        session.add(node)
        jobs = [
            Job(
                team="alpha",
                requested_gpus=1,
                estimated_minutes=20,
                actual_minutes=20,
                priority=priority,
                status="queued",
                idempotency_key=key,
                submitted_at=submitted,
            )
            for key, priority, submitted in [
                ("low", "low", now),
                ("normal-old", "normal", now - timedelta(minutes=2)),
                ("normal-new", "normal", now - timedelta(minutes=1)),
                ("high", "high", now),
            ]
        ]
        session.add_all(jobs)
        session.flush()
        scheduler = Scheduler(
            session,
            NodeManager(session, application.state.provider),
            priority_aging_minutes=60,
        )
        scheduler.schedule(now)
        started = session.scalars(
            select(JobEvent)
            .where(JobEvent.event_type == "started")
            .order_by(JobEvent.id)
        ).all()
        job_by_id = {job.id: job for job in jobs}
        assert [
            job_by_id[event.job_id].idempotency_key for event in started
        ] == ["high", "normal-old", "normal-new", "low"]


def test_round_robin_serves_waiting_team_after_capacity_frees(broker):
    _, application = broker
    with application.state.session_factory() as session:
        now = application.state.clock.now(session)
        for index in range(9):
            session.add(
                Node(
                    node_type="gpu-s",
                    total_gpus=1,
                    allocated_gpus=0,
                    reserved_gpus=0,
                    status="launching",
                    assigned_team=f"occupied-{index}",
                    launched_at=now,
                    ready_at=now + timedelta(hours=1),
                    idle_since=None,
                    billing_cursor=now,
                    hourly_price=1,
                    interruptible=False,
                )
            )
        alpha = Job(
            team="alpha",
            requested_gpus=1,
            estimated_minutes=30,
            actual_minutes=30,
            priority="normal",
            status="queued",
            idempotency_key="alpha",
            submitted_at=now,
        )
        beta = Job(
            team="beta",
            requested_gpus=1,
            estimated_minutes=30,
            actual_minutes=30,
            priority="normal",
            status="queued",
            idempotency_key="beta",
            submitted_at=now,
        )
        session.add_all([alpha, beta])
        session.flush()
        scheduler = Scheduler(
            session,
            NodeManager(session, application.state.provider),
        )
        scheduler.schedule(now)
        assert alpha.reserved_node_id is not None
        assert beta.reserved_node_id is None

        occupied_node = session.scalars(
            select(Node).where(Node.assigned_team == "occupied-0")
        ).one()
        occupied_node.status = "terminated"
        session.flush()
        scheduler.schedule(now)
        assert beta.reserved_node_id is not None


def test_restart_recovers_launching_node(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'restart.db'}"
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import create_app
    from app.services.provider import FakeCloudProvider

    config = replace(
        settings,
        database_url=database_url,
        readiness_failure_probability=0,
    )
    provider = FakeCloudProvider(
        readiness_failure_probability=0, readiness_delay_minutes=4
    )
    first_app = create_app(database_url=database_url, config=config, provider=provider)
    with TestClient(first_app) as first_client:
        submitted = submit(first_client, key="persistent")
        job_id = submitted.json()["id"]

    second_app = create_app(database_url=database_url, config=config, provider=provider)
    with TestClient(second_app) as second_client:
        recovered = second_client.get(f"/jobs/{job_id}").json()
        assert recovered["status"] == "queued"
        assert any(event["event_type"] == "submitted" for event in recovered["events"])
        second_client.post("/simulator/advance", json={"minutes": 4})
        assert second_client.get(f"/jobs/{job_id}").json()["status"] == "running"


def test_trace_replay_preserves_outcomes_and_rejects_invalid_gpu_rows(tmp_path):
    trace = tmp_path / "mini-trace.csv"
    trace.write_text(
        "submitted_at,team,gpus,estimated_minutes,actual_minutes,priority,outcome\n"
        "2025-03-03T00:00:00Z,vision,1,10,1,normal,succeeded\n"
        "2025-03-03T00:00:00Z,vision,1,10,1,low,failed\n"
        "2025-03-03T00:00:00Z,speech,1,10,1,high,cancelled\n"
        "2025-03-03T00:00:00Z,nlp,3,10,1,normal,succeeded\n",
        encoding="utf-8",
    )
    result = replay_trace(trace)["comparison"]["priority_vs_fifo"]["priority"]

    assert result["total_jobs"] == 3
    assert result["rejected_invalid_rows"] == 1
    assert result["wait_by_team"]["vision"]["outcomes"] == {
        "succeeded": 1,
        "failed": 1,
    }
    assert result["wait_by_team"]["speech"]["outcomes"] == {"cancelled": 1}
