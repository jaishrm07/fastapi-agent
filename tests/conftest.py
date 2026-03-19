from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from talent_assignment.app_factory import create_inprocess_stack
from talent_assignment.shared.config import AppSettings


@pytest.fixture
def repo_path() -> Path:
    return Path(__file__).parent / "fixtures" / "sample_repo"


@pytest.fixture
def settings() -> AppSettings:
    return AppSettings(environment="testing", graph_backend="memory", log_level="DEBUG")


@pytest.fixture
def apps(settings: AppSettings):
    return create_inprocess_stack(settings=settings)


@pytest.fixture
async def gateway_client(apps):
    transport = httpx.ASGITransport(app=apps["gateway"])
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def gateway_test_client(apps):
    with TestClient(apps["gateway"]) as client:
        yield client
