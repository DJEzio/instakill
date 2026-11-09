"""Service layer: orchestration and business rules.

Services open a connection, call repositories, apply rules, and raise domain errors.
They know nothing about HTTP (status codes and query parsing live in app/api).
"""
import numpy as np

from app import repositories as repo
from app import search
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
