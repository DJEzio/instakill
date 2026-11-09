"""`strategy=learned` (Week 5): the MLP trained in Lab 05 scores every candidate.

* `predict` is copied unchanged from the Lab 05 notebook: raw signals (n, 6) -> P(like). Pure, NumPy only.
* `learned_features` computes the six Lab 05 signals for InstaKill posts with the constants stored in
  the model file (half-life, popularity window, caps). Using different formulas or constants than the
  notebook would feed the network inputs it never saw in training (train/serve skew).

Mapping from the lab to InstaKill: movie -> post, rating >= 4 -> like, first rating -> created_at,
movie genres -> post #hashtags.
"""
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.feed import Candidate, hashtags

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "like_model.npz"
DAY_SECONDS = 86_400


def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -60, 60)))


def predict(saved, features):
    """Raw signals (n, 6) in the order saved['features'] -> P(like) for each row. Pure: no I/O, no globals."""
    x = (features - saved["mu"]) / saved["sd"]
    hidden = np.tanh(x @ saved["W1"] + saved["b1"])
    return sigmoid((hidden @ saved["W2"] + saved["b2"])[:, 0])


@lru_cache(maxsize=4)
def load_model(path: str = str(MODEL_PATH)) -> dict:
    saved = dict(np.load(path))
    expected = ["freshness", "affinity", "popularity", "activity", "lifetime", "age"]
    if list(saved["features"]) != expected:
        raise ValueError(f"model expects features {list(saved['features'])}, this code computes {expected}")
    return saved


@dataclass(frozen=True)
class LearnedSignals:
    """What is known before `now` (all counts exclude likes at or after `now`)."""
    tag_counts: dict = field(default_factory=dict)       # tag -> how many of the user's liked posts carry it
    user_likes: int = 0                                  # likes the user has given
    recent_likes: dict = field(default_factory=dict)     # post_id -> likes inside the model's popularity window
    lifetime_likes: dict = field(default_factory=dict)   # post_id -> likes ever


def learned_features(candidates: list[Candidate], signals: LearnedSignals, now: datetime, saved: dict) -> np.ndarray:
    """The (len(candidates), 6) matrix of Lab 05 signals, same formulas as LiveSignals.features."""
    n = len(candidates)
    if n == 0:
        return np.zeros((0, 6))
    age_days = np.array([max(0.0, (now - c.created_at).total_seconds()) / DAY_SECONDS for c in candidates])
    freshness = 0.5 ** (age_days / float(saved["half_life_days"]))

    total = sum(signals.tag_counts.values())
    affinity = np.zeros(n)
    if total > 0:
        for i, c in enumerate(candidates):
            tags = hashtags(c.content)
            matching = sum(signals.tag_counts.get(t, 0) for t in tags)
            affinity[i] = matching / (total * max(len(tags), 1))

    recent = np.array([signals.recent_likes.get(c.post_id, 0) for c in candidates], dtype=float)
    popularity = recent / max(max(signals.recent_likes.values(), default=0), 1)

    cap = float(saved["activity_cap"])
    activity = np.full(n, min(1.0, np.log1p(signals.user_likes) / np.log1p(cap)))

    lifetime_counts = np.array([signals.lifetime_likes.get(c.post_id, 0) for c in candidates], dtype=float)
    lifetime = np.log1p(lifetime_counts) / np.log1p(max(max(signals.lifetime_likes.values(), default=0), 1))

    age = np.minimum(1.0, age_days / float(saved["age_cap_days"]))
    return np.column_stack([freshness, affinity, popularity, activity, lifetime, age])


def rank_learned(candidates: list[Candidate], signals: LearnedSignals, now: datetime, saved: dict,
                 limit: int) -> list[tuple[float, Candidate]]:
    """Top `limit` by descending P(like), ties by ascending post_id. Pure."""
    if limit <= 0 or not candidates:
        return []
    probabilities = predict(saved, learned_features(candidates, signals, now, saved))
    post_ids = np.array([c.post_id for c in candidates])
    order = np.lexsort((post_ids, -probabilities))[:limit]
    return [(float(probabilities[i]), candidates[i]) for i in order]
