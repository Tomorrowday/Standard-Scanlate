from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scanlate.tracker.config import Config
from scanlate.tracker.db import Database
from scanlate.tracker.main import create_app


def make_config(tmp_path: Path) -> Config:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return Config(
        base_dir=tmp_path,
        data_dir=data_dir,
        db_url=f"sqlite:///{data_dir / 'test.db'}",
        frontend_dist=None,
    )


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return make_config(tmp_path)


@pytest.fixture
def db(config: Config) -> Database:
    database = Database(config.db_url)
    database.create_all()
    yield database
    database.dispose()


@pytest.fixture
def client(config: Config):
    app = create_app(config, start_worker=False, migrate=False)
    with TestClient(app) as test_client:
        yield test_client
