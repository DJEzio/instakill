"""HTTP edge: query/path parsing, status codes, response shapes. Delegates to app.services."""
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


@router.get("/posts/{post_id}", response_model=Post)
def get_post(post_id: int) -> Post:
    try:
        return services.get_post(post_id)
    except services.NotFound as error:
        raise _not_found(error)
