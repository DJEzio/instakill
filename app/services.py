"""Service layer: orchestration and business rules.

Services open a connection, call repositories, apply rules, and raise domain errors.
They know nothing about HTTP (status codes and query parsing live in app/api).
"""
from collections import Counter
from datetime import datetime, timedelta, timezone

import numpy as np

from app import repositories as repo
from app import feed, learned, moderation, search
from app.db.database import get_connection
from app.domain.models import Post, User


class NotFound(Exception):
    """A requested entity does not exist."""


class Conflict(Exception):
    """The request clashes with existing data (duplicate username, already following, ...)."""


class Invalid(Exception):
    """The request is well-formed but not allowed (for example following yourself)."""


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
STRATEGIES = ("for_you", "chronological", "learned")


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
        if strategy == "learned":
            saved = learned.load_model()
            window = timedelta(days=int(saved["popularity_days"]))
            tag_counts = Counter(t for content in repo.liked_contents(conn, user_id, now) for t in feed.hashtags(content))
            signals = learned.LearnedSignals(
                tag_counts=dict(tag_counts),
                user_likes=repo.user_like_count(conn, user_id, now),
                recent_likes=repo.like_counts(conn, now - window, now),
                lifetime_likes=repo.like_counts(conn, None, now),
            )
            ranked = learned.rank_learned(candidates, signals, now, saved, limit)
            return [(posts[c.post_id], s) for s, c in ranked]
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


# ----------------------------------------------------------------------------- CRUD (Week 5)
def _require_user(conn, user_id: int) -> User:
    user = repo.get_user(conn, user_id)
    if user is None:
        raise NotFound(f"user {user_id} not found")
    return user


def _require_post(conn, post_id: int) -> Post:
    post = repo.get_post(conn, post_id)
    if post is None:
        raise NotFound(f"post {post_id} not found")
    return post


def create_user(username: str) -> User:
    with get_connection() as conn:
        if repo.username_taken(conn, username):
            raise Conflict(f"username {username!r} is taken")
        return repo.create_user(conn, username, utc_now())


def rename_user(user_id: int, username: str) -> User:
    with get_connection() as conn:
        _require_user(conn, user_id)
        if repo.username_taken(conn, username, except_id=user_id):
            raise Conflict(f"username {username!r} is taken")
        repo.rename_user(conn, user_id, username)
        return repo.get_user(conn, user_id)


def delete_user(user_id: int) -> None:
    with get_connection() as conn:
        _require_user(conn, user_id)
        repo.delete_user(conn, user_id)


def create_post(user_id: int, content: str, spam_filter=None) -> Post:
    """Creates the post and flags it: spam_status ok / spam / unchecked. A post is never rejected for spam."""
    with get_connection() as conn:
        _require_user(conn, user_id)
    status = moderation.spam_status(spam_filter, content)      # outside the connection: a model can be slow
    with get_connection() as conn:
        return repo.create_post(conn, user_id, content, utc_now(), status)


def update_post(post_id: int, content: str, spam_filter=None) -> Post:
    """New content means a new verdict: the post is checked again."""
    with get_connection() as conn:
        _require_post(conn, post_id)
    status = moderation.spam_status(spam_filter, content)
    with get_connection() as conn:
        _require_post(conn, post_id)
        repo.update_post(conn, post_id, content, status)
        return repo.get_post(conn, post_id)


def delete_post(post_id: int) -> None:
    with get_connection() as conn:
        _require_post(conn, post_id)
        repo.delete_post(conn, post_id)


def follow(follower_id: int, followee_id: int) -> None:
    if follower_id == followee_id:
        raise Invalid("a user cannot follow themselves")
    with get_connection() as conn:
        _require_user(conn, follower_id)
        _require_user(conn, followee_id)
        if repo.follows(conn, follower_id, followee_id):
            raise Conflict(f"user {follower_id} already follows user {followee_id}")
        repo.create_follow(conn, follower_id, followee_id, utc_now())


def unfollow(follower_id: int, followee_id: int) -> None:
    with get_connection() as conn:
        if not repo.follows(conn, follower_id, followee_id):
            raise NotFound(f"user {follower_id} does not follow user {followee_id}")
        repo.delete_follow(conn, follower_id, followee_id)


def list_following(user_id: int) -> list[int]:
    with get_connection() as conn:
        _require_user(conn, user_id)
        return sorted(repo.followee_ids(conn, user_id))


def like(user_id: int, post_id: int) -> None:
    with get_connection() as conn:
        _require_user(conn, user_id)
        _require_post(conn, post_id)
        if repo.has_liked(conn, user_id, post_id):
            raise Conflict(f"user {user_id} already liked post {post_id}")
        repo.create_like(conn, user_id, post_id, utc_now())


def unlike(user_id: int, post_id: int) -> None:
    with get_connection() as conn:
        if not repo.has_liked(conn, user_id, post_id):
            raise NotFound(f"user {user_id} has not liked post {post_id}")
        repo.delete_like(conn, user_id, post_id)


def list_likes(post_id: int) -> list[int]:
    with get_connection() as conn:
        _require_post(conn, post_id)
        return repo.post_like_user_ids(conn, post_id)
