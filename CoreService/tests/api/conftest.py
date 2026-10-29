"""Isolated local HTTP service fixtures."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
def settings(tmp_path: Path) -> AppSettings:
    return AppSettings(data_dir=tmp_path / "data", allowed_origins=["http://localhost:3000"])


@pytest.fixture
def client(settings: AppSettings) -> Iterator[TestClient]:
    with TestClient(
        create_app(settings),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as instance:
        yield instance
