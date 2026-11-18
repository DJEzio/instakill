from scripts.seed_movielens import build, hashtag

MOVIES = {10: ("Alpha (1999)", ["Drama", "Sci-Fi"]), 20: ("Beta (2001)", ["Comedy"]), 30: ("Gamma (2005)", [])}
# (user, movie, ts, rating)
RATINGS = [(1, 10, 100, 5.0), (2, 10, 100, 4.0), (2, 20, 150, 4.5), (3, 20, 160, 2.0),
           (3, 10, 200, 4.0), (3, 30, 210, 4.0), (1, 30, 220, 4.0), (2, 30, 230, 4.0), (1, 20, 240, 4.0)]


def test_mapping_and_author_rule():
    t = build(RATINGS, MOVIES)
    posts = {p[0]: p for p in t["posts"]}
    assert posts[10][1] == 1                       # first rater, lowest id on a tie at ts=100
    assert posts[10][2] == "Alpha (1999) #drama #scifi"
    assert posts[30][2] == "Gamma (2005)"
    assert [u[1] for u in t["users"]] == ["ml_1", "ml_2", "ml_3"]


def test_likes_threshold_and_no_self_likes():
    likes = {(u, p) for u, p, _ in build(RATINGS, MOVIES)["likes"]}
    assert (3, 20) not in likes                    # rating 2.0 is not a like
    assert (1, 10) not in likes                    # user 1 authored post 10
    assert (2, 10) in likes and (1, 20) in likes


def test_follows_are_derived_from_past_likes_only():
    ratings = [(9, m, m, 4.0) for m in (1, 2, 3, 4)] + [(5, m, 100 + m, 4.0) for m in (1, 2, 3, 4)]
    t = build(ratings, {})
    assert t["follows"] == [(5, 9, "1970-01-01 00:01:43")]   # at the 3rd liked post of author 9 (ts=103)


def test_hashtag():
    assert hashtag("Film-Noir") == "#filmnoir" and hashtag("Sci-Fi") == "#scifi"
