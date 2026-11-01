from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def app_paths(tmp_path: Path):
    from jobscraper.paths import AppPaths

    return AppPaths.create(tmp_path / "data").ensure()


@pytest.fixture
def config(app_paths):
    from jobscraper.config import load_config

    return load_config(app_paths, create=True)


@pytest.fixture
def db(app_paths):
    from jobscraper.db import Database

    database = Database(app_paths.data_db)
    database.initialize()
    return database
