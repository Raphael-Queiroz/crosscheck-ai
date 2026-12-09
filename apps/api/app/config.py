from functools import lru_cache
from typing import Self

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Configuration read from environment variables."""

    database_url: str
    session_secret: str
    turnstile_secret: str
    visitor_token_ttl_hours: int
    chunk_chars: int = 1000
    chunk_overlap: int = 150
    retrieval_top_k: int = 8
    retrieval_candidates: int = 30
    retrieval_rrf_k: int = 60

    @field_validator("session_secret", "turnstile_secret")
    @classmethod
    def not_blank(cls, value: str) -> str:
        # An empty HMAC key would make visitor tokens trivial to forge.
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator(
        "visitor_token_ttl_hours",
        "chunk_chars",
        "retrieval_top_k",
        "retrieval_candidates",
        "retrieval_rrf_k",
    )
    @classmethod
    def positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be positive")
        return value

    @model_validator(mode="after")
    def valid_chunk_overlap(self) -> Self:
        if self.chunk_overlap < 0 or self.chunk_overlap >= self.chunk_chars:
            raise ValueError("chunk_overlap must be >= 0 and < chunk_chars")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
