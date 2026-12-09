from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Configuration read from environment variables."""

    database_url: str
    session_secret: str
    turnstile_secret: str
    visitor_token_ttl_hours: int

    @field_validator("session_secret", "turnstile_secret")
    @classmethod
    def not_blank(cls, value: str) -> str:
        # An empty HMAC key would make visitor tokens trivial to forge.
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("visitor_token_ttl_hours")
    @classmethod
    def positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be positive")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
