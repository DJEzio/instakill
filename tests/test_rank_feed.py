import copy
from datetime import datetime, timedelta

from app.feed import Candidate, FeedSignals, affinity, freshness, popularity, rank_chronological, rank_feed

NOW = datetime(2026, 11, 1, 12, 0, 0)
WEIGHTS = {"freshness": 1.0, "affinity": 1.0, "popularity": 1.0}


def make(post_id, author, hours_old, content="post"):
    return Candidate(post_id, author, content, NOW - timedelta(hours=hours_old))


def test_signals_are_in_range_and_match_formulas():
    signals = FeedSignals(followed=frozenset({2}), tag_counts={"#food": 3, "#travel": 1}, recent_likes={1: 4, 2: 2})
    fresh = make(1, 2, 0, "#food")
    assert freshness(fresh, NOW) == 1.0
    assert abs(freshness(make(9, 3, 24), NOW) - 0.5) < 1e-12           # one half-life
    assert abs(affinity(fresh, signals) - (0.5 * 1 + 0.5 * 3 / 4)) < 1e-12
    assert affinity(make(2, 3, 1, "no tags"), signals) == 0.0
    assert popularity(fresh, signals) == 1.0 and popularity(make(2, 3, 1), signals) == 0.5
    assert popularity(make(3, 3, 1), FeedSignals()) == 0.0               # cold start: no likes anywhere


def test_ordering_by_descending_score():
    signals = FeedSignals(recent_likes={3: 10})
    candidates = [make(1, 5, 48), make(2, 5, 1), make(3, 5, 48)]
    ranked = rank_feed(candidates, signals, NOW, WEIGHTS, limit=3)
    assert [c.post_id for _, c in ranked] == [3, 2, 1]
    scores = [s for s, _ in ranked]
    assert scores == sorted(scores, reverse=True)


def test_tie_break_by_ascending_post_id():
    candidates = [make(9, 5, 5), make(4, 5, 5), make(7, 5, 5)]
    ranked = rank_feed(candidates, FeedSignals(), NOW, WEIGHTS, limit=3)
    assert [c.post_id for _, c in ranked] == [4, 7, 9]
    assert [c.post_id for c in rank_chronological(candidates, 3)] == [4, 7, 9]


def test_limit_and_empty_input():
    candidates = [make(i, 5, i) for i in range(1, 30)]
    assert len(rank_feed(candidates, FeedSignals(), NOW, WEIGHTS, limit=5)) == 5
    assert rank_feed([], FeedSignals(), NOW, WEIGHTS, limit=5) == []
    assert rank_feed(candidates, FeedSignals(), NOW, WEIGHTS, limit=0) == []


def test_deterministic_and_inputs_not_mutated():
    candidates = [make(i, i % 3, i * 2, "#food" if i % 2 else "#music") for i in range(1, 20)]
    signals = FeedSignals(followed=frozenset({1}), tag_counts={"#food": 2}, recent_likes={5: 3, 6: 1})
    before = (copy.deepcopy(candidates), copy.deepcopy(signals), dict(WEIGHTS))
    first = rank_feed(candidates, signals, NOW, WEIGHTS, limit=10)
    second = rank_feed(list(reversed(candidates)), signals, NOW, WEIGHTS, limit=10)   # input order must not matter
    assert first == second
    assert (candidates, signals, WEIGHTS) == before


def test_rank_feed_accepts_a_generator():
    ranked = rank_feed((make(i, 5, i) for i in range(1, 6)), FeedSignals(), NOW, WEIGHTS, limit=2)
    assert [c.post_id for _, c in ranked] == [1, 2]
