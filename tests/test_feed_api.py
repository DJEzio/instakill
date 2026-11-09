def test_for_you_feed_over_seeded_db(client):
    body = client.get("/feed?user_id=1&limit=10").json()
    assert body["user_id"] == 1 and body["strategy"] == "for_you"
    posts = body["posts"]
    assert 1 <= len(posts) <= 10
    assert all({"post_id", "user_id", "content", "created_at", "score"} <= set(p) for p in posts)
    assert all(p["user_id"] != 1 for p in posts), "own posts are not candidates"
    keys = [(-p["score"], p["post_id"]) for p in posts]
    assert keys == sorted(keys)


def test_feed_excludes_liked_posts(client, seeded_db):
    import sqlite3

    conn = sqlite3.connect(seeded_db)
    liked = {r[0] for r in conn.execute('SELECT post_id FROM "like" WHERE user_id = 1')}
    conn.close()
    posts = client.get("/feed?user_id=1&limit=50").json()["posts"]
    assert liked and not liked & {p["post_id"] for p in posts}


def test_chronological_feed(client):
    posts = client.get("/feed?user_id=2&strategy=chronological&limit=5").json()["posts"]
    assert len(posts) == 5 and all("score" not in p for p in posts)
    keys = [p["created_at"] for p in posts]
    assert keys == sorted(keys, reverse=True)


def test_cold_start_user_gets_a_feed(client):
    posts = client.get("/feed?user_id=8").json()["posts"]          # heidi follows nobody: the cold-start case
    assert len(posts) == 20


def test_feed_errors(client):
    assert client.get("/feed?user_id=999").status_code == 404
    assert client.get("/feed").status_code == 422
    assert client.get("/feed?user_id=1&limit=0").status_code == 422
    assert client.get("/feed?user_id=1&limit=51").status_code == 422
    assert client.get("/feed?user_id=1&strategy=random").status_code == 422
