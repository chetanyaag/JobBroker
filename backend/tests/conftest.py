from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app
from app.services.provider import FakeCloudProvider


@pytest.fixture
def broker(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'broker.db'}"
    config = replace(
        settings,
        database_url=database_url,
        idle_timeout_minutes=2,
        priority_aging_minutes=10,
        readiness_failure_probability=0,
        capacity_failure_probability=0,
    )
    provider = FakeCloudProvider(
        readiness_failure_probability=0,
        readiness_delay_minutes=4,
        random_seed=2,
    )
    application = create_app(
        database_url=database_url,
        config=config,
        provider=provider,
    )
    with TestClient(application) as client:
        yield client, application
