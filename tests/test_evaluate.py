"""Tests for scripts/evaluate.py, on fixture databases in a temporary directory (never instakill.db)."""
import contextlib
import math
import random
import sqlite3
from datetime import datetime, timedelta

import pytest

from scripts import evaluate

START = datetime(2020, 1, 1)
TAGS = ["#food", "#travel", "#music", "#python", "#running"]


def make_fixture_db(path, seed=7):
    """12 users, 60 posts over 60 days, random likes and like-derived follows; deterministic for a seed."""
    rng = random.Random(seed)
    conn = sqlite3.connect(path)
    from app.db.database import SCHEMA

    conn.executescript(SCHEMA)
    ts = lambda days: (START + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    for u in range(1, 13):
        conn.execute("INSERT INTO user (id, username, created_at) VALUES (?, ?, ?)", (u, f"u{u}", ts(0)))
    for p in range(1, 61):
        conn.execute("INSERT INTO post (id, user_id, content, created_at) VALUES (?, ?, ?, ?)",
                     (p, rng.randint(1, 12), f"post {p} {rng.choice(TAGS)}", ts(p - 1 + 0.5)))
    authors = dict(conn.execute("SELECT id, user_id FROM post"))
    for u in range(1, 13):
        for p in rng.sample(range(1, 61), 20):
            if authors[p] != u:
                conn.execute('INSERT INTO "like" (user_id, post_id, created_at) VALUES (?, ?, ?)',
                             (u, p, ts(p - 1 + 0.5 + rng.uniform(0.01, 3))))
    for u in range(1, 13):
        target = (u % 12) + 1
        conn.execute("INSERT INTO follow (follower_id, followee_id, created_at) VALUES (?, ?, ?)", (u, target, ts(rng.uniform(0, 60))))
    conn.commit()
    conn.close()
    return path


@pytest.fixture()
def fixture_db(tmp_path):
    return make_fixture_db(tmp_path / "fixture.db")


# ----------------------------------------------------------------------------- NDCG@10 on hand-made rankings
def test_ndcg_no_relevant_post_in_the_ranking():
    assert evaluate.ndcg_at_k([1, 2, 3], {99}) == 0.0
    assert evaluate.ndcg_at_k([], {1}) == 0.0
    assert evaluate.ndcg_at_k([1, 2], set()) == 0.0


def test_ndcg_all_relevant_first_is_perfect():
    assert evaluate.ndcg_at_k([5, 6, 7, 1, 2], {5, 6, 7}) == pytest.approx(1.0)
    assert evaluate.ndcg_at_k(list(range(1, 11)), set(range(1, 30))) == pytest.approx(1.0)   # more relevant than k


def test_ndcg_one_relevant_post_at_position_3():
    # position 3 (1-based) is i = 2: DCG = 1 / log2(4) = 0.5, ideal DCG = 1
    assert evaluate.ndcg_at_k([10, 11, 12, 13], {12}) == pytest.approx(1 / math.log2(4)) == pytest.approx(0.5)


def test_ndcg_two_relevant_mixed():
    expected = (1 / math.log2(2) + 1 / math.log2(5)) / (1 / math.log2(2) + 1 / math.log2(3))
    assert evaluate.ndcg_at_k([1, 9, 9, 2], {1, 2}) == pytest.approx(expected)


# ----------------------------------------------------------------------------- no leakage
def test_snapshot_has_nothing_at_or_after_the_cutoff(fixture_db, tmp_path):
    cutoff = datetime(2020, 2, 10)
    snapshot = tmp_path / "snap.db"
    evaluate.make_snapshot(fixture_db, snapshot, cutoff)
    t = cutoff.strftime("%Y-%m-%d %H:%M:%S")
    with contextlib.closing(sqlite3.connect(snapshot)) as conn:
        for table in ('"like"', "post", "follow"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE created_at >= ?", (t,)).fetchone()[0] == 0
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0
        orphan_likes = conn.execute('SELECT COUNT(*) FROM "like" WHERE post_id NOT IN (SELECT id FROM post)').fetchone()[0]
        assert orphan_likes == 0
    with contextlib.closing(sqlite3.connect(fixture_db)) as conn:       # the source is untouched
        assert conn.execute('SELECT COUNT(*) FROM "like" WHERE created_at >= ?', (t,)).fetchone()[0] > 0


def test_relevant_posts_exist_in_the_snapshot_and_users_qualify(fixture_db, tmp_path):
    cutoff = datetime(2020, 2, 10)
    snapshot = tmp_path / "snap.db"
    evaluate.make_snapshot(fixture_db, snapshot, cutoff)
    users = evaluate.evaluation_users(fixture_db, snapshot, cutoff)
    assert users
    with contextlib.closing(sqlite3.connect(snapshot)) as conn:
        posts = {r[0] for r in conn.execute("SELECT id FROM post")}
    for u in users:
        assert u["likes_before"] >= 3 and len(u["relevant"]) >= 1 and u["relevant"] <= posts


# ----------------------------------------------------------------------------- determinism
def test_two_runs_give_identical_reports(fixture_db, tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    evaluate.run(fixture_db, None, 42, first, dashboard=False, n_boot=300)
    evaluate.run(fixture_db, None, 42, second, dashboard=False, n_boot=300)
    assert (first / "eval_results.csv").read_bytes() == (second / "eval_results.csv").read_bytes()
    assert (first / "baseline_table.md").read_bytes() == (second / "baseline_table.md").read_bytes()
    header = (first / "eval_results.csv").read_text().splitlines()[0]
    assert header == "user_id,strategy,ndcg_at_10,n_relevant,user_group"


def test_dashboard_is_static_and_self_contained(fixture_db, tmp_path):
    pytest.importorskip("matplotlib")
    evaluate.run(fixture_db, None, 42, tmp_path / "r", dashboard=True, n_boot=200)
    html = (tmp_path / "r" / "dashboard.html").read_text()
    assert html.count("data:image/png;base64,") >= 3
    assert "<script" not in html and "http://" not in html and "https://" not in html


# ----------------------------------------------------------------------------- the product is evaluated, not a copy
def test_script_calls_the_same_service_function_as_get_feed(fixture_db, tmp_path, monkeypatch):
    from app import services

    calls = []
    original = services.get_feed

    def counting(user_id, limit, strategy="for_you", now=None, weights=None):
        calls.append((user_id, limit, strategy, now))
        return original(user_id, limit, strategy, now=now, weights=weights)

    monkeypatch.setattr(services, "get_feed", counting)
    result = evaluate.run(fixture_db, None, 42, tmp_path / "r", dashboard=False, n_boot=100)
    n_users = len({r["user_id"] for r in result["rows"]})
    assert len(calls) == n_users * len(evaluate.API_STRATEGIES)
    assert {c[2] for c in calls} == set(evaluate.API_STRATEGIES)
    cutoff = datetime.strptime(result["meta"]["cut-off T"].replace(" UTC", ""), "%Y-%m-%d %H:%M:%S")
    assert all(c[1] == 10 and c[3] == cutoff for c in calls)


def test_get_feed_endpoint_uses_that_same_function(client, monkeypatch):
    from app import services

    calls = []
    monkeypatch.setattr(services, "get_feed", lambda *a, **k: calls.append(a) or [])
    assert client.get("/feed?user_id=1&strategy=learned").status_code == 200
    assert calls == [(1, 20, "learned")]
