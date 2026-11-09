"""Service layer: orchestration and business rules.

Services open a connection, call repositories, apply rules, and raise domain errors.
They know nothing about HTTP (status codes and query parsing live in app/api).
"""
from collections import Counter
from datetime import datetime, timezone

import numpy as np

from app import repositories as repo
from app import feed, search
from app.db.database import get_connection
from app.domain.models import Post, User


class NotFound(Exception):
    """A requested entity does not exist."""


def get_user(user_id: int) -> User:
    with get_connection() as conn:
        user = repo.get_user(conn, user_id)
    if user is None:
        raise NotFound(f"user {user_id} not found")
    return user


def list_users() -> list[User]:
    with get_connection() as conn:
        return repo.list_users(conn)


def get_post(post_id: int) -> Post:
    with get_connection() as conn:
        post = repo.get_post(conn, post_id)
    if post is None:
        raise NotFound(f"post {post_id} not found")
    return post


def list_posts(limit: int, offset: int) -> list[Post]:
    with get_connection() as conn:
        return repo.list_posts(conn, limit, offset)


def list_posts_by_user(user_id: int) -> list[Post]:
    with get_connection() as conn:
        if repo.get_user(conn, user_id) is None:
            raise NotFound(f"user {user_id} not found")
        return repo.list_posts_by_user(conn, user_id)


# ----------------------------------------------------------------------------- search (Week 3)
class _SearchIndex:
    """Post embeddings kept in memory; rebuilt only when the posts change."""

    def __init__(self):
        self.encoder = None
        self.fingerprint = None
        self.posts: list[Post] = []
        self.post_ids = np.zeros(0, dtype=int)
        self.vectors = np.zeros((0, 0))

    def refresh(self, conn) -> None:
        if self.encoder is None:
            self.encoder = search.make_encoder()
        fingerprint = repo.posts_fingerprint(conn)
        if fingerprint != self.fingerprint:
            self.posts = repo.all_posts(conn)
            self.post_ids = np.array([p.id for p in self.posts], dtype=int)
            self.vectors = self.encoder.encode([p.content for p in self.posts])
            self.fingerprint = fingerprint


_INDEX = _SearchIndex()


def search_posts(query: str, k: int) -> list[tuple[Post, float]]:
    with get_connection() as conn:
        _INDEX.refresh(conn)
    if not _INDEX.posts:
        return []
    query_vector = _INDEX.encoder.encode([query])[0]
    scores = search.cosine_similarity(query_vector, _INDEX.vectors)
    picked = [i for i in search.stable_top_k(scores, _INDEX.post_ids, k) if scores[i] > 0]
    return [(_INDEX.posts[i], float(scores[i])) for i in picked]


# ----------------------------------------------------------------------------- feed (Week 4)
STRATEGIES = ("for_you", "chronological")


def utc_now() -> datetime:
    """The only place that reads the clock. Tests replace it."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _candidate(post: Post) -> feed.Candidate:
    return feed.Candidate(post.id, post.user_id, post.content, post.created_at)


def get_feed(user_id: int, limit: int, strategy: str = "for_you", now: datetime | None = None,
             weights: dict | None = None) -> list[tuple[Post, float | None]]:
    now = now or utc_now()
    with get_connection() as conn:
        if repo.get_user(conn, user_id) is None:
            raise NotFound(f"user {user_id} not found")
        posts = {p.id: p for p in repo.feed_candidates(conn, user_id, now)}
        candidates = [_candidate(p) for p in posts.values()]
        if strategy == "chronological":
            return [(posts[c.post_id], None) for c in feed.rank_chronological(candidates, limit)]
        if strategy != "for_you":
            raise ValueError(f"unknown strategy {strategy!r}")
        tag_counts = Counter(tag for content in repo.liked_contents(conn, user_id, now) for tag in feed.hashtags(content))
        signals = feed.FeedSignals(
            followed=frozenset(repo.followee_ids(conn, user_id)),
            tag_counts=dict(tag_counts),
            recent_likes=repo.like_counts(conn, feed.popularity_window_start(now), now),
        )
    ranked = feed.rank_feed(candidates, signals, now, weights or feed.DEFAULT_WEIGHTS, limit)
    return [(posts[c.post_id], s) for s, c in ranked]
