from datetime import datetime, timedelta

import numpy as np

from app.feed import Candidate
from app.learned import LearnedSignals, learned_features, load_model, predict, rank_learned

NOW = datetime(2026, 11, 1, 12, 0, 0)

# the three golden rows printed by the Lab 05 export cell: same inputs must give the same P(like)
GOLDEN = [
    ([0.020159, 0.15, 0.0, 0.222999, 0.518748, 0.675891], 0.36293),
    ([0.387413, 0.1, 0.0, 0.222999, 0.0, 0.164167], 0.012219),
    ([0.023264, 0.1, 0.0, 0.222999, 0.459336, 0.651094], 0.206008),
]


def test_golden_rows_reproduce_the_notebook():
    saved = load_model()
    for row, expected in GOLDEN:
        assert abs(predict(saved, np.array([row]))[0] - expected) < 1e-5


def test_constants_match_the_notebook():
    saved = load_model()
    assert int(saved["half_life_days"]) == 3 * 365 and int(saved["popularity_days"]) == 365
    assert int(saved["activity_cap"]) == 500 and int(saved["age_cap_days"]) == 25 * 365


def test_features_follow_the_lab_formulas():
    saved = load_model()
    old = Candidate(1, 2, "#food", NOW - timedelta(days=3 * 365))
    new = Candidate(2, 3, "#food #travel", NOW)
    signals = LearnedSignals(tag_counts={"#food": 3, "#music": 1}, user_likes=4,
                             recent_likes={1: 2, 2: 1}, lifetime_likes={1: 5, 2: 1})
    x = learned_features([old, new], signals, NOW, saved)
    assert x.shape == (2, 6) and x.min() >= 0 and x.max() <= 1
    assert abs(x[0, 0] - 0.5) < 1e-12                                  # one half-life
    assert abs(x[0, 1] - 3 / 4) < 1e-12 and abs(x[1, 1] - 3 / 8) < 1e-12
    assert x[0, 2] == 1.0 and x[1, 2] == 0.5
    assert abs(x[0, 3] - np.log1p(4) / np.log1p(500)) < 1e-12
    assert x[0, 4] == 1.0
    assert abs(x[0, 5] - 3 / 25) < 1e-12


def test_rank_learned_order_and_tie_break():
    saved = load_model()
    same = [Candidate(i, 1, "#food", NOW) for i in (5, 3, 4)]
    ranked = rank_learned(same, LearnedSignals(), NOW, saved, limit=2)
    assert [c.post_id for _, c in ranked] == [3, 4]
    assert 0.0 < ranked[0][0] < 1.0


def test_learned_strategy_over_seeded_db(client):
    body = client.get("/feed?user_id=1&strategy=learned&limit=10").json()
    assert body["strategy"] == "learned" and 1 <= len(body["posts"]) <= 10
    keys = [(-p["score"], p["post_id"]) for p in body["posts"]]
    assert keys == sorted(keys) and all(0 <= p["score"] <= 1 for p in body["posts"])
