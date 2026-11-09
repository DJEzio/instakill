"""Every test gets its own freshly seeded SQLite file, so tests never touch instakill.db."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def seeded_db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setenv("INSTAKILL_DB", str(path))
    from app import services
    from scripts.seed_db import FIXED_ANCHOR, seed

    seed(FIXED_ANCHOR)
    monkeypatch.setattr(services, "utc_now", lambda: FIXED_ANCHOR)
    return path


@pytest.fixture()
def client(seeded_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
