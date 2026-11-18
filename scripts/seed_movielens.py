"""MovieLens seeder: fills an InstaKill database from MovieLens `latest-small`, so that the feed has a real past.

    python -m scripts.seed_movielens --zip ../data/ml-latest-small.zip [--db instakill.db]

The data is NOT in the repository (GroupLens terms): download the zip in a browser and point --zip at it.

Mapping (the same one Labs 04-05 use), deterministic for a given zip:

| MovieLens | InstaKill |
|---|---|
| user `u` | user id `u`, username `ml_<u>`, created_at = their first rating |
| movie `m` that has at least one rating | post id `m`, created_at = the first time anybody rated it |
| the first person who rated `m` (lowest user id on a tie) | the post's author |
| title + genres | content: `"<title> #drama #comedy"` (genres become hashtags, lower case, letters/digits only) |
| rating >= 4 | a like at the rating's timestamp (a user's like of their own post is dropped) |
| (derived) | **follow** A -> B at the moment A likes their 3rd post authored by B |

The follow rule only looks at likes that already happened, so any snapshot at a time T can rebuild the same
follows from the likes before T: the follows that exist at T are exactly those with created_at < T.
"""
import argparse
import csv
import io
import re
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.database import get_connection, init_db  # noqa: E402

LIKE_THRESHOLD = 4.0
FOLLOW_AFTER_LIKES = 3
DEFAULT_ZIP_LOCATIONS = [Path("data/ml-latest-small.zip"), Path("../data/ml-latest-small.zip"), Path("ml-latest-small.zip")]


def _ts(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def hashtag(genre: str) -> str:
    return "#" + re.sub(r"[^a-z0-9]", "", genre.lower())


def read_movielens(source: Path) -> tuple[list, dict]:
    """(ratings [(user, movie, ts, rating)], movies {movie: (title, genres)}) from the zip or an extracted folder."""
    def rows(name):
        if source.is_dir():
            return list(csv.DictReader(open(source / name, newline="", encoding="utf-8")))
        with zipfile.ZipFile(source) as archive:
            member = next(n for n in archive.namelist() if n.endswith("/" + name) or n == name)
            return list(csv.DictReader(io.TextIOWrapper(archive.open(member), encoding="utf-8", newline="")))

    ratings = [(int(r["userId"]), int(r["movieId"]), int(r["timestamp"]), float(r["rating"])) for r in rows("ratings.csv")]
    movies = {int(r["movieId"]): (r["title"], [g for g in r["genres"].split("|") if g != "(no genres listed)"])
              for r in rows("movies.csv")}
    return ratings, movies


def build(ratings: list, movies: dict) -> dict:
    """Pure: MovieLens rows -> the rows of the four InstaKill tables."""
    ratings = sorted(ratings, key=lambda r: (r[2], r[0], r[1]))                 # time order, deterministic ties
    user_first, post_first, author = {}, {}, {}
    for user, movie, ts, _ in ratings:
        user_first.setdefault(user, ts)
        if movie not in post_first:
            post_first[movie], author[movie] = ts, user
        elif ts == post_first[movie] and user < author[movie]:
            author[movie] = user

    users = [(u, f"ml_{u}", _ts(user_first[u])) for u in sorted(user_first)]
    posts = []
    for movie in sorted(post_first):
        title, genres = movies.get(movie, (f"movie {movie}", []))
        content = " ".join([title] + [hashtag(g) for g in genres])
        posts.append((movie, author[movie], content, _ts(post_first[movie])))

    likes, follows, liked_from = [], [], defaultdict(int)
    followed = set()
    for user, movie, ts, rating in ratings:
        if rating < LIKE_THRESHOLD or author[movie] == user:
            continue
        likes.append((user, movie, _ts(ts)))
        target = author[movie]
        liked_from[(user, target)] += 1
        if liked_from[(user, target)] == FOLLOW_AFTER_LIKES and (user, target) not in followed:
            followed.add((user, target))
            follows.append((user, target, _ts(ts)))
    return {"users": users, "posts": posts, "likes": likes, "follows": follows}


def seed(source: Path) -> dict:
    ratings, movies = read_movielens(source)
    tables = build(ratings, movies)
    init_db()
    with get_connection() as conn:
        for table in ('"like"', "follow", "post", "user"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM sqlite_sequence")
        conn.executemany("INSERT INTO user (id, username, created_at) VALUES (?, ?, ?)", tables["users"])
        conn.executemany("INSERT INTO post (id, user_id, content, created_at) VALUES (?, ?, ?, ?)", tables["posts"])
        conn.executemany('INSERT INTO "like" (user_id, post_id, created_at) VALUES (?, ?, ?)', tables["likes"])
        conn.executemany("INSERT INTO follow (follower_id, followee_id, created_at) VALUES (?, ?, ?)", tables["follows"])
        conn.commit()
    return {name: len(rows) for name, rows in tables.items()}


def find_zip(given: str | None) -> Path:
    candidates = [Path(given)] if given else DEFAULT_ZIP_LOCATIONS
    for path in candidates:
        if path.exists():
            return path
    raise SystemExit("ml-latest-small.zip not found: download it from "
                     "https://files.grouplens.org/datasets/movielens/ml-latest-small.zip and pass --zip PATH")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zip", help="path to ml-latest-small.zip (or the extracted folder)")
    parser.add_argument("--db", help="database file (default: instakill.db, or $INSTAKILL_DB)")
    args = parser.parse_args(argv)
    if args.db:
        import os
        os.environ["INSTAKILL_DB"] = args.db
    counts = seed(find_zip(args.zip))
    print("Seeded from MovieLens: " + ", ".join(f"{n} {k}" for k, n in counts.items()))


if __name__ == "__main__":
    main()
