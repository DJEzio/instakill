"""Request bodies for the write endpoints (Week 5). These are HTTP shapes, not domain models."""
from pydantic import BaseModel, Field, field_validator


class UsernameBody(BaseModel):
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_]+$")


class PostCreateBody(BaseModel):
    user_id: int
    content: str = Field(min_length=1, max_length=500)

    @field_validator("content")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content must not be blank")
        return value.strip()


class PostUpdateBody(BaseModel):
    content: str = Field(min_length=1, max_length=500)

    @field_validator("content")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content must not be blank")
        return value.strip()


class FollowBody(BaseModel):
    followee_id: int


class LikeBody(BaseModel):
    user_id: int


class TextBody(BaseModel):
    """Week 9: the text for /funnyfy and /moderation/check."""
    text: str = Field(min_length=1, max_length=500)

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value
