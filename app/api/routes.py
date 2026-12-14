"""HTTP edge: query/path parsing, status codes, response shapes. Delegates to app.services."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app import funnyfy as funny
from app import moderation, services
from app.api.deps import get_classifier_filter, get_llm_client, get_llm_filter, get_spam_filter
from app.api.schemas import FollowBody, LikeBody, PostCreateBody, PostUpdateBody, TextBody, UsernameBody
from app.domain.models import Post, User

router = APIRouter()


def _not_found(error: services.NotFound) -> HTTPException:
    return HTTPException(status_code=404, detail=str(error))


def _http(call):
    """Runs a service call and maps domain errors to HTTP status codes."""
    try:
        return call()
    except services.NotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except services.Conflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except services.Invalid as error:
        raise HTTPException(status_code=422, detail=str(error))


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
             strategy: Literal["for_you", "chronological", "learned"] = Query("for_you")) -> dict:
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


# ----------------------------------------------------------------------------- CRUD (Week 5)
@router.post("/users", response_model=User, status_code=201)
def create_user(body: UsernameBody) -> User:
    return _http(lambda: services.create_user(body.username))


@router.patch("/users/{user_id}", response_model=User)
def rename_user(user_id: int, body: UsernameBody) -> User:
    return _http(lambda: services.rename_user(user_id, body.username))


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int) -> Response:
    _http(lambda: services.delete_user(user_id))
    return Response(status_code=204)


@router.post("/posts", response_model=Post, status_code=201)
def create_post(body: PostCreateBody, spam_filter=Depends(get_spam_filter)) -> Post:
    return _http(lambda: services.create_post(body.user_id, body.content, spam_filter))


@router.patch("/posts/{post_id}", response_model=Post)
def update_post(post_id: int, body: PostUpdateBody, spam_filter=Depends(get_spam_filter)) -> Post:
    return _http(lambda: services.update_post(post_id, body.content, spam_filter))


@router.delete("/posts/{post_id}", status_code=204)
def delete_post(post_id: int) -> Response:
    _http(lambda: services.delete_post(post_id))
    return Response(status_code=204)


@router.get("/users/{user_id}/following")
def list_following(user_id: int) -> dict:
    return {"user_id": user_id, "following": _http(lambda: services.list_following(user_id))}


@router.post("/users/{user_id}/following", status_code=201)
def follow(user_id: int, body: FollowBody) -> dict:
    _http(lambda: services.follow(user_id, body.followee_id))
    return {"follower_id": user_id, "followee_id": body.followee_id}


@router.delete("/users/{user_id}/following/{followee_id}", status_code=204)
def unfollow(user_id: int, followee_id: int) -> Response:
    _http(lambda: services.unfollow(user_id, followee_id))
    return Response(status_code=204)


@router.get("/posts/{post_id}/likes")
def list_likes(post_id: int) -> dict:
    user_ids = _http(lambda: services.list_likes(post_id))
    return {"post_id": post_id, "count": len(user_ids), "user_ids": user_ids}


@router.post("/posts/{post_id}/likes", status_code=201)
def like(post_id: int, body: LikeBody) -> dict:
    _http(lambda: services.like(body.user_id, post_id))
    return {"user_id": body.user_id, "post_id": post_id}


@router.delete("/posts/{post_id}/likes/{user_id}", status_code=204)
def unlike(post_id: int, user_id: int) -> Response:
    _http(lambda: services.unlike(user_id, post_id))
    return Response(status_code=204)


# ----------------------------------------------------------------------------- LLM features (Week 9)
@router.post("/funnyfy")
def funnyfy(body: TextBody, client=Depends(get_llm_client)) -> dict:
    """A funnier rewrite, as a suggestion: nothing is saved."""
    try:
        return funny.funnyfy(body.text, client)
    except funny.LLMUnavailable:
        raise HTTPException(status_code=503, detail="the language model is unavailable or too slow, try again later")
    except funny.InvalidAnswer:
        raise HTTPException(status_code=502, detail="the language model did not return a valid suggestion")


@router.post("/moderation/check")
def moderation_check(body: TextBody, classifier=Depends(get_classifier_filter), llm=Depends(get_llm_filter)) -> dict:
    """Both filters on one text; nothing is saved. A failing filter answers with a null verdict."""
    return {"classifier": moderation.timed_check(classifier, body.text),
            "llm": moderation.timed_check(llm, body.text)}
