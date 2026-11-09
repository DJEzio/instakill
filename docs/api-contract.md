# InstaKill API contract

All responses are JSON. Timestamps are ISO 8601, UTC, without offset (`2026-11-01T12:00:00`).
Validation errors return **422** with FastAPI's standard `detail` body; missing entities return **404** `{"detail": "..."}`.

## Health

| Method | Path | Response |
|---|---|---|
| GET | `/health` | `{"status": "ok"}` |

## Users and posts (read, Week 2)

| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/users` | — | list of `User` `{id, username, created_at}` ordered by `id` |
| GET | `/users/{user_id}` | — | `User`, or 404 |
| GET | `/users/{user_id}/posts` | — | list of `Post` `{id, user_id, content, created_at}`, newest first, ties by `id`; 404 for an unknown user |
| GET | `/posts` | `limit` 1..100 (default 20), `offset` ≥ 0 | list of `Post`, newest first, ties by `id` |
| GET | `/posts/{post_id}` | — | `Post`, or 404 |

## Search (Week 3)

`GET /search?q=<text>&k=<1..50>`

- `q` is required, 1–200 characters, not blank; `k` defaults to 10.
- Response: `{"query": str, "k": int, "results": [{post_id, id, user_id, content, created_at, score}]}`
- Results are ordered by descending cosine `score`; equal scores use ascending `post_id`. Posts with score 0 are not returned, so fewer than `k` results is normal.
- Encoder: deterministic hashing encoder (default, NumPy only) or `all-MiniLM-L6-v2` with `INSTAKILL_ENCODER=minilm`.

## Feed (Week 4)

`GET /feed?user_id=<int>&limit=<1..50>&strategy=for_you|chronological`

| Parameter | Rules |
|---|---|
| `user_id` | required integer; unknown user → **404** |
| `limit` | 1..50, default 20; out of range → **422** |
| `strategy` | `for_you` (default) or `chronological`; anything else → **422** |

Response **200**:

```json
{
  "user_id": 1,
  "strategy": "for_you",
  "posts": [
    {"post_id": 30, "user_id": 8, "content": "sunrise from the ridge this morning #travel",
     "created_at": "2026-11-01T06:00:00", "score": 1.912345}
  ]
}
```

- At most `limit` posts. `for_you` posts carry a numeric `score` and are ordered by descending score; `chronological` posts have no `score` and are ordered by newest `created_at`. In both, equal values are ordered by ascending `post_id`.
- Candidates: every post created up to now, except the user's own posts and the posts the user already liked.
