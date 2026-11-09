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

`GET /feed?user_id=<int>&limit=<1..50>&strategy=for_you|chronological|learned`

| Parameter | Rules |
|---|---|
| `user_id` | required integer; unknown user → **404** |
| `limit` | 1..50, default 20; out of range → **422** |
| `strategy` | `for_you` (default), `chronological`, or `learned` (Week 5); anything else → **422** |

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

- At most `limit` posts. `for_you` and `learned` posts carry a numeric `score` and are ordered by descending score; `chronological` posts have no `score` and are ordered by newest `created_at`. In both, equal values are ordered by ascending `post_id`.
- Candidates: every post created up to now, except the user's own posts and the posts the user already liked.
- `learned`: `score` is the probability of a like, between 0 and 1, from the Lab 05 network (`models/like_model.npz`).

## Writes (Week 5)

Bodies are JSON. Usernames: 3–30 characters, letters, digits and `_`. Post content: 1–500 characters, not blank (surrounding spaces are trimmed). `created_at` is set by the server.

| Method | Path | Body | Success | Errors |
|---|---|---|---|---|
| POST | `/users` | `{"username"}` | **201** `User` | 409 username taken, 422 invalid |
| PATCH | `/users/{user_id}` | `{"username"}` | **200** `User` | 404, 409, 422 |
| DELETE | `/users/{user_id}` | — | **204**; also removes the user's posts, likes and follows | 404 |
| POST | `/posts` | `{"user_id", "content"}` | **201** `Post` | 404 unknown user, 422 |
| PATCH | `/posts/{post_id}` | `{"content"}` | **200** `Post` | 404, 422 |
| DELETE | `/posts/{post_id}` | — | **204**; also removes its likes | 404 |
| GET | `/users/{user_id}/following` | — | **200** `{"user_id", "following": [ids]}` | 404 |
| POST | `/users/{user_id}/following` | `{"followee_id"}` | **201** `{"follower_id", "followee_id"}` | 404 unknown user, 409 already following, 422 following yourself |
| DELETE | `/users/{user_id}/following/{followee_id}` | — | **204** | 404 not following |
| GET | `/posts/{post_id}/likes` | — | **200** `{"post_id", "count", "user_ids"}` | 404 |
| POST | `/posts/{post_id}/likes` | `{"user_id"}` | **201** `{"user_id", "post_id"}` | 404 unknown user or post, 409 already liked |
| DELETE | `/posts/{post_id}/likes/{user_id}` | — | **204** | 404 not liked |
