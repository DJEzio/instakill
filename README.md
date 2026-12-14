# InstaKill

Mini social-media platform for *Programming for AI*. Backend: Python + FastAPI + SQLite (stdlib `sqlite3`), NumPy for ranking and search.

## Running it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m scripts.seed_db                             # deterministic users, posts, follows, likes
uvicorn app.main:app --reload
# other terminal:
curl localhost:8000/health
curl "localhost:8000/feed?user_id=1&limit=5"
curl "localhost:8000/feed?user_id=1&limit=5&strategy=learned"
curl -X POST localhost:8000/posts -H "Content-Type: application/json" -d '{"user_id": 1, "content": "hi #python"}'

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
  learned.py         strategy=learned: Lab 05 signals + predict (pure)
  search.py          pure search: cosine similarity, stable top-k, text encoders
  db/database.py     schema bootstrap (user, post, follow, like)
  api/schemas.py     request bodies for the write endpoints
  domain/models.py   Pydantic User and Post
models/like_model.npz  network trained in Lab 05 (129 numbers, 4 KB)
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
| `week-05` | CRUD for users, posts, follows and likes; `GET /feed?strategy=learned` |
| `week-06` | no project work this week (Lab 06, Dirty Data Pipeline: course-provided, nothing to change in the repo); repo hygiene: build/IDE files untracked |
| `week-07` | MovieLens seeder; offline evaluation of the four strategies: `scripts/evaluate.py`, `reports/`, `docs/evaluation-protocol.md` |
| `week-09` | `POST /funnyfy` (tool calling), spam flagging with two filters behind one interface, `POST /moderation/check`, `docs/moderation.md` |
| `week-10` | MCP server (`python -m app.mcp_server`, :8001/mcp) with five tools over the same services, `docs/mcp.md` |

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

## Learned feed (Week 5)

`strategy=learned` ranks the same candidates by the probability of a like predicted by the one-hidden-layer network trained in Lab 05 (`models/like_model.npz`, 16 hidden neurons). `predict` in `app/learned.py` is the notebook's function unchanged; the six input signals are the notebook's formulas with the constants stored in the model file, which is the guard against train/serve skew:

| Signal | Formula (constants from the model file) |
|---|---|
| freshness | `0.5 ** (age_days / 1095)` |
| affinity | Lab genre formula with #hashtags as genres (user's liked-tag counts) |
| popularity | likes in the last 365 days ÷ the maximum over all posts |
| activity | `min(1, log(1 + user's likes) / log(1 + 500))` |
| lifetime | `log(1 + post's likes) / log(1 + max likes of any post)` |
| age | `min(1, age_days / 9125)` |

`tests/test_learned.py` checks the three golden rows printed by the notebook (same inputs → same probabilities), the constants, and each formula on a hand-made example.

Honest caveat: the network learned on movies whose ages are measured in years. InstaKill posts are hours old, so freshness ≈ 1 and age ≈ 0 for every post, and the ranking is driven mostly by affinity, popularity and lifetime likes. Retraining on InstaKill likes, once there are enough, is the fix; this is the kind of comparison Week 7's evaluation is for.

### Writes

CRUD for users, posts, follows and likes; full table in `docs/api-contract.md`. Domain errors from the services map to HTTP codes at the API edge: `NotFound` → 404, `Conflict` → 409, `Invalid` → 422.

## Offline evaluation (Week 7)

```bash
pip install -e ".[dev]"                                          # matplotlib is in the dev/eval extras only
python -m scripts.seed_movielens --zip path/to/ml-latest-small.zip
python scripts/evaluate.py                                       # [--db instakill.db] [--cutoff ISO] [--seed 42] [--out reports/]
```

A time-split replay at the moment by which 80 % of the likes had happened: each strategy answers through the same `services.get_feed` that `GET /feed` calls (plus an evaluation-only `popularity` scorer), scored with NDCG@10 per user and 95 % paired bootstrap intervals over users. Outputs, committed:

- `reports/baseline_table.md` — the table, verdicts per slice and the run metadata (reproduced byte for byte from a fresh clone);
- `reports/eval_results.csv` — one row per user and strategy;
- `reports/dashboard.html` — static, self-contained dashboard (open it with a double click).

Protocol and limitations: `docs/evaluation-protocol.md`. Headline: on 25 users, `learned` and `popularity` cannot be told apart (difference −0.008 [−0.038, +0.021]); both beat `for_you` and `chronological`.

The MovieLens zip goes in `data/` (git-ignored) or anywhere you point `--zip` at; it is never committed.

## LLM features and spam flagging (Week 9)

Needs a **local** OpenAI-compatible server, no hosted API: LM Studio (download `google/gemma-4-e2b`, start the server) or Ollama. The tests never need a model.

| Variable | Meaning | Default |
|---|---|---|
| `LLM_URL` | full URL of the chat completions endpoint | `http://localhost:1234/v1/chat/completions` (LM Studio) |
| `LLM_MODEL` | model name sent to the server | `google/gemma-4-e2b` |
| `LLM_TIMEOUT_SECONDS` | how long to wait for the LLM | `30` |
| `SPAM_FILTER` | `classifier`, `llm` or `off` | `classifier` |

Ollama: `LLM_URL=http://localhost:11434/v1/chat/completions LLM_MODEL=gemma4:e2b-it-qat`.

```bash
pip install -e ".[dev,spam]"        # spam = transformers + torch for the classifier (first use downloads ~500 MB)
SPAM_FILTER=classifier uvicorn app.main:app --reload
curl -X POST localhost:8000/funnyfy -H "Content-Type: application/json" -d '{"text": "My code worked on the first try."}'
curl -X POST localhost:8000/moderation/check -H "Content-Type: application/json" -d '{"text": "Free iPhone, link in bio"}'
```

- `POST /funnyfy`: the model must call the tool `propose_rewrite(rewritten_text, style)` (parameters = the JSON schema of a Pydantic model); one retry; `503` if the server is down or slow, `502` if there is still no valid call. Nothing is saved.
- Spam flagging: `app/moderation.py` defines `SpamFilter.check(text) -> Verdict` with two implementations (`ClassifierSpamFilter`, `LLMSpamFilter`, the Lab 09 structured-output request). `POST /posts` and `PATCH /posts/{id}` store `spam_status` (`ok` / `spam` / `unchecked`); posts are flagged, never rejected; a failing filter gives `unchecked`. The API gets the filter through a FastAPI dependency and does not know which one is active.
- `POST /moderation/check`: both filters on one text, with latency; saves nothing.
- Without `.[spam]` installed, `SPAM_FILTER=classifier` cannot load the model, so new posts are stored `unchecked`.

Decision and numbers: `docs/moderation.md`. Contract: `docs/api-contract.md`.

## MCP server (Week 10)

```bash
MCP_USER_ID=1 MCP_ALLOWED_HOSTS=<tunnel-host> python -m app.mcp_server     # http://127.0.0.1:8001/mcp
```

| Variable | Meaning |
|---|---|
| `MCP_USER_ID` | the demo user every tool acts as (required; the model never chooses a user) |
| `MCP_ALLOWED_HOSTS` | extra host names, comma-separated, e.g. the tunnel's (`localhost:*` and `127.0.0.1:*` are always allowed) |
| `MCP_ALLOWED_ORIGINS` | extra allowed `Origin` values, if a client gets `403 Invalid Origin header` |

Tools: `search_posts`, `get_feed`, `funnyfy`, `check_spam` (read-only) and `create_post` (write). Details, ChatGPT setup and the prompt-injection test: `docs/mcp.md`. Use a copy of a seeded database: the server has no authentication.
