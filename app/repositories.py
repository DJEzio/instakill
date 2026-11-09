"""Repository layer: the only module that talks SQL.

Each function takes an open sqlite3 connection and returns domain models (or plain
values). No HTTP, no business rules.
"""
import sqlite3
from datetime import datetime

from app.domain.models import Post, User


def _user(row: sqlite3.Row) -> User:
    return User(id=row["id"], username=row["username"], created_at=_ts(row["created_at"]))


def _post(row: sqlite3.Row) -> Post:
    return Post(id=row["id"], user_id=row["user_id"], content=row["content"], created_at=_ts(row["created_at"]))


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


# ----------------------------------------------------------------------------- users
def get_user(conn: sqlite3.Connection, user_id: int) -> User | None:
    row = conn.execute("SELECT * FROM user WHERE id = ?", (user_id,)).fetchone()
    return _user(row) if row else None


def list_users(conn: sqlite3.Connection) -> list[User]:
    return [_user(r) for r in conn.execute("SELECT * FROM user ORDER BY id")]


# ----------------------------------------------------------------------------- posts
def get_post(conn: sqlite3.Connection, post_id: int) -> Post | None:
    row = conn.execute("SELECT * FROM post WHERE id = ?", (post_id,)).fetchone()
    return _post(row) if row else None


def list_posts(conn: sqlite3.Connection, limit: int, offset: int = 0) -> list[Post]:
    rows = conn.execute("SELECT * FROM post ORDER BY created_at DESC, id ASC LIMIT ? OFFSET ?", (limit, offset))
    return [_post(r) for r in rows]


def list_posts_by_user(conn: sqlite3.Connection, user_id: int) -> list[Post]:
    rows = conn.execute("SELECT * FROM post WHERE user_id = ? ORDER BY created_at DESC, id ASC", (user_id,))
    return [_post(r) for r in rows]


def all_posts(conn: sqlite3.Connection) -> list[Post]:
    return [_post(r) for r in conn.execute("SELECT * FROM post ORDER BY id")]


def posts_fingerprint(conn: sqlite3.Connection) -> tuple:
    """Cheap value that changes whenever posts are added, removed or edited (used to refresh the search index)."""
    row = conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0), COALESCE(SUM(LENGTH(content)), 0) FROM post").fetchone()
    return tuple(row)
