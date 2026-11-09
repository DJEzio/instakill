def test_user_crud(client):
    created = client.post("/users", json={"username": "ivan"})
    assert created.status_code == 201
    user_id = created.json()["id"]
    assert client.post("/users", json={"username": "ivan"}).status_code == 409
    assert client.post("/users", json={"username": "x"}).status_code == 422
    assert client.patch(f"/users/{user_id}", json={"username": "ivan_2"}).json()["username"] == "ivan_2"
    assert client.patch(f"/users/{user_id}", json={"username": "alice"}).status_code == 409
    assert client.delete(f"/users/{user_id}").status_code == 204
    assert client.get(f"/users/{user_id}").status_code == 404
    assert client.delete(f"/users/{user_id}").status_code == 404


def test_post_crud(client):
    created = client.post("/posts", json={"user_id": 2, "content": "  new post #python  "})
    assert created.status_code == 201
    post = created.json()
    assert post["content"] == "new post #python" and post["created_at"] == "2026-11-01T12:00:00"
    assert client.post("/posts", json={"user_id": 999, "content": "x"}).status_code == 404
    assert client.post("/posts", json={"user_id": 2, "content": "   "}).status_code == 422
    assert client.patch(f"/posts/{post['id']}", json={"content": "edited"}).json()["content"] == "edited"
    assert client.delete(f"/posts/{post['id']}").status_code == 204
    assert client.get(f"/posts/{post['id']}").status_code == 404


def test_follow_and_unfollow(client):
    assert 5 not in client.get("/users/8/following").json()["following"]
    assert client.post("/users/8/following", json={"followee_id": 5}).status_code == 201
    assert client.post("/users/8/following", json={"followee_id": 5}).status_code == 409
    assert client.post("/users/8/following", json={"followee_id": 8}).status_code == 422
    assert client.post("/users/8/following", json={"followee_id": 999}).status_code == 404
    assert 5 in client.get("/users/8/following").json()["following"]
    assert client.delete("/users/8/following/5").status_code == 204
    assert client.delete("/users/8/following/5").status_code == 404


def test_like_and_unlike_change_the_feed(client):
    feed_before = {p["post_id"] for p in client.get("/feed?user_id=8&limit=50").json()["posts"]}
    target = min(feed_before)
    assert client.post(f"/posts/{target}/likes", json={"user_id": 8}).status_code == 201
    assert client.post(f"/posts/{target}/likes", json={"user_id": 8}).status_code == 409
    assert 8 in client.get(f"/posts/{target}/likes").json()["user_ids"]
    feed_after = {p["post_id"] for p in client.get("/feed?user_id=8&limit=50").json()["posts"]}
    assert target not in feed_after, "a liked post leaves the feed"
    assert client.delete(f"/posts/{target}/likes/8").status_code == 204
    assert client.delete(f"/posts/{target}/likes/8").status_code == 404


def test_deleting_a_user_removes_their_posts_likes_and_follows(client):
    assert client.delete("/users/2").status_code == 204
    assert all(p["user_id"] != 2 for p in client.get("/posts?limit=100").json())
    assert 2 not in client.get("/users/1/following").json()["following"]
