"""Every test gets its own freshly seeded SQLite file, so tests never touch instakill.db."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def no_real_models(monkeypatch):
    """Tests never load a model or call an LLM server: spam flagging is off unless a test injects a fake."""
    monkeypatch.setenv("SPAM_FILTER", "off")
    monkeypatch.setenv("LLM_URL", "http://127.0.0.1:9/v1/chat/completions")     # discard port: nothing listens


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
    app.dependency_overrides.clear()
