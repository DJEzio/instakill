"""Seeds the InstaKill database with deterministic synthetic users and posts.

Running it twice gives the same database: existing rows are deleted first.
Timestamps are fixed (UTC) so that tests and demos are reproducible.
"""
from datetime import datetime, timedelta

from app.db.database import get_connection, init_db

ANCHOR = datetime(2026, 11, 1, 12, 0, 0)          # all seeded timestamps are relative to this moment (UTC)

USERS = ["alice", "bob", "carol", "dave", "erin", "frank", "grace", "heidi"]

# (author id, content, hours before ANCHOR)
POSTS = [
    (1, "hello world, this is my first post", 240),
    (1, "does anyone else think the feed is chronological only? boring", 200),
    (2, "just shipped a cosine similarity search, feels great", 180),
    (3, "spam spam spam buy now click here", 170),
    (4, "benchmarking my ranker against popularity baseline today", 150),
    (5, "red-team week is going to be brutal, good luck everyone", 140),
]


def _ts(hours_before: float) -> str:
    return (ANCHOR - timedelta(hours=hours_before)).strftime("%Y-%m-%d %H:%M:%S")


def reset(conn) -> None:
    for table in ("post", "user"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence")


def seed() -> None:
    init_db()
    with get_connection() as conn:
        reset(conn)
        for index, username in enumerate(USERS):
            conn.execute("INSERT INTO user (username, created_at) VALUES (?, ?)", (username, _ts(400 - index)))
        for user_id, content, hours in POSTS:
            conn.execute("INSERT INTO post (user_id, content, created_at) VALUES (?, ?, ?)", (user_id, content, _ts(hours)))
        conn.commit()
    print(f"Seeded {len(USERS)} users and {len(POSTS)} posts.")


if __name__ == "__main__":
    seed()
