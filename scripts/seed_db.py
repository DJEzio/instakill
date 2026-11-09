"""Seeds the InstaKill database with deterministic synthetic users, posts, follows and likes.

Running it twice gives the same database: existing rows are deleted first.
Timestamps are relative to an anchor moment (UTC): by default the current hour, so a demo feed is
"live"; tests pass a fixed anchor (FIXED_ANCHOR) so that their results are reproducible.
Posts carry #hashtags; the feed uses them as topics (affinity to the topics a user liked).
"""
import random
from datetime import datetime, timedelta, timezone

from app.db.database import get_connection, init_db

FIXED_ANCHOR = datetime(2026, 11, 1, 12, 0, 0)    # used by the tests
SEED = 42

USERS = ["alice", "bob", "carol", "dave", "erin", "frank", "grace", "heidi"]

# (author id, content, hours before ANCHOR). The first six are the Week 1 starter posts.
POSTS = [
    (1, "hello world, this is my first post", 240),
    (1, "does anyone else think the feed is chronological only? boring", 200),
    (2, "just shipped a cosine similarity search, feels great", 180),
    (3, "spam spam spam buy now click here", 170),
    (4, "benchmarking my ranker against popularity baseline today", 150),
    (5, "red-team week is going to be brutal, good luck everyone", 140),
    (1, "pasta night: a 15-minute recipe #cooking", 130),
    (2, "numpy broadcasting finally clicked for me #python", 120),
    (3, "best street food in lisbon #travel #food", 110),
    (4, "my first 5k training plan #running", 100),
    (5, "quiet jazz playlist for studying #music", 96),
    (6, "budget-friendly restaurant opened near the station #food", 90),
    (7, "type hints made my code review easier #python", 84),
    (8, "weekend hike without a car #travel", 80),
    (1, "homemade bread, second attempt #cooking", 72),
    (2, "vectorised code was 100x faster than my loop #python", 66),
    (3, "night train to vienna, worth it #travel", 60),
    (4, "easy jogging route beside the river #running", 54),
    (5, "live music this weekend? #music", 50),
    (6, "cheapest lunch menu in town #food", 46),
    (7, "why dictionary keys must be hashable #python", 40),
    (8, "what to pack for a short mountain trip #travel", 36),
    (1, "15-minute curry for busy weeks #cooking #food", 30),
    (2, "heapq top-k beats sorting everything #python", 26),
    (3, "cheap flights hack that actually works #travel", 22),
    (4, "interval training for beginners #running", 18),
    (5, "new album, perfect background for reading #music", 14),
    (6, "street tacos review #food", 10),
    (7, "pytest fixtures explained simply #python", 8),
    (8, "sunrise from the ridge this morning #travel", 6),
    (1, "one-pan dinner idea #cooking", 4),
    (3, "packing list for a weekend in rome #travel", 2),
    (5, "vinyl haul from the flea market #music", 1),
]

# who follows whom (follower, followee); user 8 (heidi) follows nobody: the cold-start example
FOLLOWS = [
    (1, 2), (1, 3), (1, 6),
    (2, 1), (2, 7), (2, 4),
    (3, 1), (3, 8), (3, 6),
    (4, 2), (4, 5),
    (5, 4), (5, 3),
    (6, 1), (6, 3), (6, 2),
    (7, 2), (7, 4),
]

# each user's favourite topics: they like most posts in these topics and a few others at random
TASTES = {1: ["#food", "#travel"], 2: ["#python"], 3: ["#travel", "#cooking"], 4: ["#running", "#python"],
          5: ["#music"], 6: ["#food", "#cooking"], 7: ["#python", "#running"], 8: []}


def _ts(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def build_likes(anchor: datetime) -> list[tuple[int, int, str]]:
    rng = random.Random(SEED)
    likes = []
    for user_id, topics in TASTES.items():
        for post_id, (author, content, hours) in enumerate(POSTS, start=1):
            if author == user_id:
                continue
            match = any(topic in content for topic in topics)
            if rng.random() < (0.7 if match else 0.08):
                delay = rng.uniform(0.2, min(hours, 48))           # a like always comes after the post
                likes.append((user_id, post_id, _ts(anchor - timedelta(hours=hours) + timedelta(hours=delay))))
    return likes


def reset(conn) -> None:
    for table in ('"like"', "follow", "post", "user"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence")


def current_hour() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, minute=0, second=0, microsecond=0)


def seed(anchor: datetime | None = None) -> None:
    anchor = anchor or current_hour()
    init_db()
    likes = build_likes(anchor)
    with get_connection() as conn:
        reset(conn)
        for index, username in enumerate(USERS):
            conn.execute("INSERT INTO user (username, created_at) VALUES (?, ?)",
                         (username, _ts(anchor - timedelta(hours=400 - index))))
        for user_id, content, hours in POSTS:
            conn.execute("INSERT INTO post (user_id, content, created_at) VALUES (?, ?, ?)",
                         (user_id, content, _ts(anchor - timedelta(hours=hours))))
        conn.executemany("INSERT INTO follow (follower_id, followee_id, created_at) VALUES (?, ?, ?)",
                         [(a, b, _ts(anchor - timedelta(hours=300))) for a, b in FOLLOWS])
        conn.executemany('INSERT INTO "like" (user_id, post_id, created_at) VALUES (?, ?, ?)', likes)
        conn.commit()
    print(f"Anchor (now) = {anchor} UTC. Seeded {len(USERS)} users, {len(POSTS)} posts, {len(FOLLOWS)} follows and {len(likes)} likes.")


if __name__ == "__main__":
    seed()
