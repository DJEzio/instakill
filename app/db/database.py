"""SQLite bootstrap for InstaKill. Uses the stdlib sqlite3 module.

The database file defaults to `instakill.db` at the repository root and can be
overridden with the INSTAKILL_DB environment variable (the tests use a temporary file).
"""
import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent.parent / "instakill.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS user (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS post (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES user(id),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    spam_status TEXT NOT NULL DEFAULT 'unchecked' CHECK (spam_status IN ('ok', 'spam', 'unchecked'))
);

CREATE INDEX IF NOT EXISTS idx_post_user ON post(user_id);

CREATE TABLE IF NOT EXISTS follow (
    follower_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    followee_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (follower_id, followee_id),
    CHECK (follower_id <> followee_id)
);

CREATE TABLE IF NOT EXISTS "like" (
    user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
    post_id INTEGER NOT NULL REFERENCES post(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, post_id)
);

CREATE INDEX IF NOT EXISTS idx_like_post ON "like"(post_id);
"""


def db_path() -> Path:
    return Path(os.environ.get("INSTAKILL_DB", DEFAULT_DB_PATH))


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Week 9: databases created before spam flagging get the spam_status column (existing posts: unchecked)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(post)")}
    if "spam_status" not in columns:
        conn.execute("ALTER TABLE post ADD COLUMN spam_status TEXT NOT NULL DEFAULT 'unchecked' "
                     "CHECK (spam_status IN ('ok', 'spam', 'unchecked'))")


if __name__ == "__main__":
    init_db()
    print(f"Initialized database at {db_path()}")
