def test_list_users(client):
    users = client.get("/users").json()
    assert [u["username"] for u in users][:2] == ["alice", "bob"]


def test_get_user_and_404(client):
    assert client.get("/users/1").json()["username"] == "alice"
    assert client.get("/users/999").status_code == 404


def test_user_posts_newest_first(client):
    posts = client.get("/users/1/posts").json()
    assert len(posts) >= 2
    assert all(p["user_id"] == 1 for p in posts)
    assert [p["created_at"] for p in posts] == sorted((p["created_at"] for p in posts), reverse=True)


def test_posts_limit_validation(client):
    assert len(client.get("/posts?limit=3").json()) == 3
    assert client.get("/posts?limit=0").status_code == 422
    assert client.get("/posts/999").status_code == 404
