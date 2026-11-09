import numpy as np

from app.search import HashingEncoder, cosine_similarity, stable_top_k


def test_cosine_handles_zero_vectors():
    corpus = np.array([[1.0, 0.0], [0.0, 1.0], [0.5, 0.0], [0.0, 0.0]])
    assert np.allclose(cosine_similarity(np.array([1.0, 0.0]), corpus), [1.0, 0.0, 1.0, 0.0])
    assert np.isfinite(cosine_similarity(np.zeros(2), corpus)).all()


def test_stable_top_k_tie_break_by_post_id():
    assert list(stable_top_k(np.array([0.7, 0.9, 0.9]), np.array([7, 5, 2]), k=2)) == [2, 1]
    assert len(stable_top_k(np.array([0.1]), np.array([1]), k=5)) == 1
    assert len(stable_top_k(np.array([0.1]), np.array([1]), k=0)) == 0


def test_hashing_encoder_is_deterministic_and_normalized():
    a, b = HashingEncoder().encode(["beginner running route"]), HashingEncoder().encode(["beginner running route"])
    assert np.array_equal(a, b)
    assert abs(np.linalg.norm(a[0]) - 1.0) < 1e-9


def test_search_endpoint(client):
    body = client.get("/search?q=ranker baseline&k=3").json()
    assert body["results"] and body["results"][0]["post_id"] == 5
    scores = [r["score"] for r in body["results"]]
    assert scores == sorted(scores, reverse=True) and len(scores) <= 3
    assert client.get("/search?q=&k=3").status_code == 422
    assert client.get("/search?q=x&k=99").status_code == 422
