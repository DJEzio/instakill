"""Feed ranking (Week 4). Pure functions: no clock, no database, no HTTP, no mutation of inputs.

    score = w_freshness * freshness + w_affinity * affinity + w_popularity * popularity

Every signal is in [0, 1]:

* freshness  = 0.5 ** (age_hours / FRESHNESS_HALF_LIFE_HOURS)          (1.0 brand new, 0.5 after one day)
* affinity   = 0.5 * follows_author + 0.5 * topic_affinity
               follows_author is 1 if the user follows the post's author, else 0;
               topic_affinity is the Lab 04 genre formula applied to #hashtags:
               sum(user's like-count of each tag of the post) / (user's total tag likes * number of tags)
* popularity = likes of the post in the last POPULARITY_WINDOW_HOURS / likes of the most-liked post in that window
"""
import heapq
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

FRESHNESS_HALF_LIFE_HOURS = 24.0
POPULARITY_WINDOW_HOURS = 7 * 24

# Why these weights (see README, "Feed"): in Lab 04 popularity was the strongest single signal and
# freshness the second; genre affinity alone was weak. InstaKill also has the follow graph, an explicit
# "I want to see this person" signal that MovieLens lacks, so affinity gets the largest weight here.
DEFAULT_WEIGHTS = {"freshness": 1.0, "affinity": 1.5, "popularity": 1.0}

HASHTAG = re.compile(r"#\w+")


def hashtags(content: str) -> tuple[str, ...]:
    return tuple(sorted(set(tag.lower() for tag in HASHTAG.findall(content))))


@dataclass(frozen=True)
class Candidate:
    post_id: int
    user_id: int            # author
    content: str
    created_at: datetime


@dataclass(frozen=True)
class FeedSignals:
    """Everything the ranker may know about the requesting user and the posts, computed before `now`."""
    followed: frozenset = frozenset()                       # author ids the user follows
    tag_counts: dict = field(default_factory=dict)          # tag -> how many liked posts of the user carry it
    recent_likes: dict = field(default_factory=dict)        # post_id -> likes inside the popularity window


def freshness(candidate: Candidate, now: datetime) -> float:
    age_hours = max(0.0, (now - candidate.created_at).total_seconds() / 3600)
    return 0.5 ** (age_hours / FRESHNESS_HALF_LIFE_HOURS)


def topic_affinity(candidate: Candidate, signals: FeedSignals) -> float:
    tags = hashtags(candidate.content)
    total = sum(signals.tag_counts.values())
    if not tags or total == 0:
        return 0.0
    return sum(signals.tag_counts.get(tag, 0) for tag in tags) / (total * len(tags))


def affinity(candidate: Candidate, signals: FeedSignals) -> float:
    follows = 1.0 if candidate.user_id in signals.followed else 0.0
    return 0.5 * follows + 0.5 * topic_affinity(candidate, signals)


def popularity(candidate: Candidate, signals: FeedSignals) -> float:
    top = max(signals.recent_likes.values(), default=0)
    return signals.recent_likes.get(candidate.post_id, 0) / top if top else 0.0


def score(candidate: Candidate, signals: FeedSignals, now: datetime, weights: dict) -> float:
    return (weights["freshness"] * freshness(candidate, now)
            + weights["affinity"] * affinity(candidate, signals)
            + weights["popularity"] * popularity(candidate, signals))


def rank_feed(candidates, signals: FeedSignals, now: datetime, weights: dict, limit: int) -> list[tuple[float, Candidate]]:
    """Top `limit` candidates as (score, candidate), by descending score, ties by ascending post_id.

    Heap-based top-k: O(C log k) for C candidates, memory O(k) beyond the input.
    """
    if limit <= 0:
        return []
    scored = ((score(c, signals, now, weights), c) for c in candidates)
    return heapq.nsmallest(limit, scored, key=lambda pair: (-pair[0], pair[1].post_id))


def rank_chronological(candidates, limit: int) -> list[Candidate]:
    """Newest first, ties by ascending post_id. Heap-based as well: O(C log k)."""
    if limit <= 0:
        return []
    return heapq.nsmallest(limit, candidates, key=lambda c: (-c.created_at.timestamp(), c.post_id))


def popularity_window_start(now: datetime) -> datetime:
    return now - timedelta(hours=POPULARITY_WINDOW_HOURS)
