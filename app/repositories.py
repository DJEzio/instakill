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
    return Post(id=row["id"], user_id=row["user_id"], content=row["content"], created_at=_ts(row["created_at"]),
                spam_status=row["spam_status"])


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


# ----------------------------------------------------------------------------- follows and likes (Week 4)
def followee_ids(conn: sqlite3.Connection, user_id: int) -> set[int]:
    return {r[0] for r in conn.execute("SELECT followee_id FROM follow WHERE follower_id = ?", (user_id,))}


def liked_post_ids(conn: sqlite3.Connection, user_id: int, before: datetime) -> set[int]:
    rows = conn.execute('SELECT post_id FROM "like" WHERE user_id = ? AND created_at < ?', (user_id, _sql(before)))
    return {r[0] for r in rows}


def liked_contents(conn: sqlite3.Connection, user_id: int, before: datetime) -> list[str]:
    rows = conn.execute('SELECT p.content FROM "like" l JOIN post p ON p.id = l.post_id '
                        'WHERE l.user_id = ? AND l.created_at < ?', (user_id, _sql(before)))
    return [r[0] for r in rows]


def like_counts(conn: sqlite3.Connection, since: datetime | None, before: datetime) -> dict[int, int]:
    """post_id -> number of likes in [since, before) (since=None: from the beginning)."""
    if since is None:
        rows = conn.execute('SELECT post_id, COUNT(*) FROM "like" WHERE created_at < ? GROUP BY post_id', (_sql(before),))
    else:
        rows = conn.execute('SELECT post_id, COUNT(*) FROM "like" WHERE created_at >= ? AND created_at < ? GROUP BY post_id',
                            (_sql(since), _sql(before)))
    return {r[0]: r[1] for r in rows}


def user_like_count(conn: sqlite3.Connection, user_id: int, before: datetime) -> int:
    return conn.execute('SELECT COUNT(*) FROM "like" WHERE user_id = ? AND created_at < ?', (user_id, _sql(before))).fetchone()[0]


def feed_candidates(conn: sqlite3.Connection, user_id: int, before: datetime) -> list[Post]:
    """Posts that exist before `before`, are not the user's own, and that the user has not liked."""
    rows = conn.execute('SELECT * FROM post p WHERE p.user_id <> ? AND p.created_at <= ? '
                        'AND NOT EXISTS (SELECT 1 FROM "like" l WHERE l.user_id = ? AND l.post_id = p.id)',
                        (user_id, _sql(before), user_id))
    return [_post(r) for r in rows]


def _sql(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


# ----------------------------------------------------------------------------- writes (Week 5)
def create_user(conn: sqlite3.Connection, username: str, created_at: datetime) -> User:
    cursor = conn.execute("INSERT INTO user (username, created_at) VALUES (?, ?)", (username, _sql(created_at)))
    return get_user(conn, cursor.lastrowid)


def rename_user(conn: sqlite3.Connection, user_id: int, username: str) -> None:
    conn.execute("UPDATE user SET username = ? WHERE id = ?", (username, user_id))


def delete_user(conn: sqlite3.Connection, user_id: int) -> None:
    """Removes the user with their posts; likes and follows go with them (ON DELETE CASCADE)."""
    conn.execute("DELETE FROM post WHERE user_id = ?", (user_id,))
    conn.execute("DELETE FROM user WHERE id = ?", (user_id,))


def username_taken(conn: sqlite3.Connection, username: str, except_id: int | None = None) -> bool:
    row = conn.execute("SELECT id FROM user WHERE username = ? AND id IS NOT ?", (username, except_id)).fetchone()
    return row is not None


def create_post(conn: sqlite3.Connection, user_id: int, content: str, created_at: datetime,
                spam_status: str = "unchecked") -> Post:
    cursor = conn.execute("INSERT INTO post (user_id, content, created_at, spam_status) VALUES (?, ?, ?, ?)",
                          (user_id, content, _sql(created_at), spam_status))
    return get_post(conn, cursor.lastrowid)


def update_post(conn: sqlite3.Connection, post_id: int, content: str, spam_status: str = "unchecked") -> None:
    conn.execute("UPDATE post SET content = ?, spam_status = ? WHERE id = ?", (content, spam_status, post_id))


def delete_post(conn: sqlite3.Connection, post_id: int) -> None:
    conn.execute("DELETE FROM post WHERE id = ?", (post_id,))


def follows(conn: sqlite3.Connection, follower_id: int, followee_id: int) -> bool:
    return conn.execute("SELECT 1 FROM follow WHERE follower_id = ? AND followee_id = ?",
                        (follower_id, followee_id)).fetchone() is not None


def create_follow(conn: sqlite3.Connection, follower_id: int, followee_id: int, created_at: datetime) -> None:
    conn.execute("INSERT INTO follow (follower_id, followee_id, created_at) VALUES (?, ?, ?)",
                 (follower_id, followee_id, _sql(created_at)))


def delete_follow(conn: sqlite3.Connection, follower_id: int, followee_id: int) -> None:
    conn.execute("DELETE FROM follow WHERE follower_id = ? AND followee_id = ?", (follower_id, followee_id))


def has_liked(conn: sqlite3.Connection, user_id: int, post_id: int) -> bool:
    return conn.execute('SELECT 1 FROM "like" WHERE user_id = ? AND post_id = ?', (user_id, post_id)).fetchone() is not None


def create_like(conn: sqlite3.Connection, user_id: int, post_id: int, created_at: datetime) -> None:
    conn.execute('INSERT INTO "like" (user_id, post_id, created_at) VALUES (?, ?, ?)', (user_id, post_id, _sql(created_at)))


def delete_like(conn: sqlite3.Connection, user_id: int, post_id: int) -> None:
    conn.execute('DELETE FROM "like" WHERE user_id = ? AND post_id = ?', (user_id, post_id))


def post_like_user_ids(conn: sqlite3.Connection, post_id: int) -> list[int]:
    return [r[0] for r in conn.execute('SELECT user_id FROM "like" WHERE post_id = ? ORDER BY user_id', (post_id,))]
