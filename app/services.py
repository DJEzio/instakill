"""Service layer: orchestration and business rules.

Services open a connection, call repositories, apply rules, and raise domain errors.
They know nothing about HTTP (status codes and query parsing live in app/api).
"""
from app import repositories as repo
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
