"""Every test gets its own freshly seeded SQLite file, so tests never touch instakill.db."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def seeded_db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setenv("INSTAKILL_DB", str(path))
    from scripts.seed_db import seed

    seed()
    return path


@pytest.fixture()
def client(seeded_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
