# InstaKill

Mini social-media platform for *Programming for AI*. Backend: Python + FastAPI + SQLite (stdlib `sqlite3`), NumPy for ranking and search.

## Running it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python scripts/seed_db.py                              # deterministic users, posts, follows, likes
uvicorn app.main:app --reload
# other terminal:
curl localhost:8000/health
curl "localhost:8000/feed?user_id=1&limit=5"

pytest                                                 # every test, one command
```

The seed is relative to the current hour, so a freshly seeded feed is "live". Tests seed their own temporary database with a fixed moment and never touch `instakill.db`.

## Layout

```text
app/
  main.py            FastAPI app, /health, router
  api/routes.py      HTTP edge: query parsing, status codes, response shapes
  services.py        orchestration and rules (the only place that reads the clock)
  repositories.py    every SQL query
  feed.py            pure feed ranking: signals, rank_feed (heap top-k)
  search.py          pure search: cosine similarity, stable top-k, text encoders
  db/database.py     schema bootstrap (user, post, follow, like)
  domain/models.py   Pydantic User and Post
scripts/seed_db.py   deterministic seed
docs/api-contract.md the endpoints, exactly
tests/               pytest
```

Boundaries: **API → services → repositories → SQLite**. `feed.py` and `search.py` do no I/O and are called by services.

## Milestones

| Tag | What |
|---|---|
| `week-01` | starter, `GET /health` |
| `week-02` | repository / service / API boundary, read endpoints for users and posts |
| `week-03` | `GET /search` (NumPy cosine similarity, deterministic top-k) |
| `week-04` | `follow` and `like` tables, seeded social graph, `GET /feed` (`for_you`, `chronological`) |

## Feed (Week 4)

`GET /feed?user_id=<int>&limit=<1..50>&strategy=for_you|chronological` — see `docs/api-contract.md`.

### Candidates and cold start

A candidate is **every post created up to now that is not the user's own and that the user has not liked**. We do not restrict candidates to followed authors: with a small network that would leave most users with an almost empty feed. Following an author instead *raises* the score of their posts (affinity).

A user who follows nobody and has liked nothing still gets a full feed: affinity is 0 for every post, so the order comes from freshness and popularity only — newest posts that people are liking right now. The seeded user 8 (`heidi`) follows nobody and shows this case.

### Signals (all between 0 and 1)

| Signal | Formula | Source |
|---|---|---|
| freshness | `0.5 ** (age_hours / 24)` — halves every day | `post.created_at` |
| affinity | `0.5 · follows_author + 0.5 · topic_affinity` | `follow` table; #hashtags of the posts the user liked |
| popularity | likes in the last 7 days ÷ likes of the most-liked post in those 7 days | `like` table |

`topic_affinity` is the Lab 04 genre formula with hashtags as genres: `Σ user's like-count of each tag of the post / (user's total tag likes × number of tags of the post)`. Only likes before `now` are used.

### Score and default weights

```text
score = 1.0 · freshness + 1.5 · affinity + 1.0 · popularity
```

Why: in Lab 04 (MovieLens) the ablation showed popularity as the strongest signal and freshness as the second, while genre-only affinity added little. InstaKill has something MovieLens does not: an explicit follow graph, a direct "I want to see this person" signal. So affinity, which contains it, gets the largest weight; freshness and popularity stay equal so that a new post can compete with a popular older one. These weights are not formally evaluated yet (that is Week 7, which is why `chronological` exists as a baseline).

### `rank_feed`

`rank_feed(candidates, signals, now, weights, limit)` in `app/feed.py`: receives `now` (never reads the clock), does no I/O, does not mutate its inputs, and returns the top `limit` as `(score, candidate)` using `heapq.nsmallest` with the key `(-score, post_id)` — descending score, ties by ascending `post_id`.

### Complexity of one `GET /feed`

With `C` candidates, `k = limit`, `L` likes and `F` follows of the requesting user:

- reading candidates, the user's likes and follows, and the 7-day like counts: `O(C + L + F)` work in SQLite (plus the like-count scan over the window);
- scoring: `O(1)` per candidate (a few dictionary lookups) → `O(C)`;
- top-k with a heap: `O(C log k)`.

Total: **`O(C log k)`** for the ranking step, dominated in practice by fetching and scoring all `C` candidates. **First to precompute:** the per-post popularity counts (a like counter maintained when likes are written, or refreshed periodically), because today every request re-aggregates the `like` table; next, each user's hashtag profile.
