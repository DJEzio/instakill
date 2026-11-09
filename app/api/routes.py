"""HTTP edge: query/path parsing, status codes, response shapes. Delegates to app.services."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from app import services
from app.domain.models import Post, User

router = APIRouter()


def _not_found(error: services.NotFound) -> HTTPException:
    return HTTPException(status_code=404, detail=str(error))


@router.get("/users", response_model=list[User])
def list_users() -> list[User]:
    return services.list_users()


@router.get("/users/{user_id}", response_model=User)
def get_user(user_id: int) -> User:
    try:
        return services.get_user(user_id)
    except services.NotFound as error:
        raise _not_found(error)


@router.get("/users/{user_id}/posts", response_model=list[Post])
def list_user_posts(user_id: int) -> list[Post]:
    try:
        return services.list_posts_by_user(user_id)
    except services.NotFound as error:
        raise _not_found(error)


@router.get("/posts", response_model=list[Post])
def list_posts(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)) -> list[Post]:
    return services.list_posts(limit, offset)


@router.get("/search")
def search_posts(q: str = Query(..., min_length=1, max_length=200), k: int = Query(10, ge=1, le=50)) -> dict:
    if not q.strip():
        raise HTTPException(status_code=422, detail="q must not be blank")
    results = services.search_posts(q, k)
    return {"query": q, "k": k,
            "results": [{**post.model_dump(), "post_id": post.id, "score": round(score, 6)} for post, score in results]}


@router.get("/posts/{post_id}", response_model=Post)
def get_post(post_id: int) -> Post:
    try:
        return services.get_post(post_id)
    except services.NotFound as error:
        raise _not_found(error)


@router.get("/feed")
def get_feed(user_id: int = Query(...), limit: int = Query(20, ge=1, le=50),
             strategy: Literal["for_you", "chronological"] = Query("for_you")) -> dict:
    try:
        ranked = services.get_feed(user_id, limit, strategy)
    except services.NotFound as error:
        raise _not_found(error)
    posts = []
    for post, score in ranked:
        item = {"post_id": post.id, "user_id": post.user_id, "content": post.content, "created_at": post.created_at}
        if score is not None:
            item["score"] = round(score, 6)
        posts.append(item)
    return {"user_id": user_id, "strategy": strategy, "posts": posts}
