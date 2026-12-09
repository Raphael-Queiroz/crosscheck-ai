from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Configuration read from environment variables."""

    database_url: str
    session_secret: str
    turnstile_secret: str

    @field_validator("session_secret", "turnstile_secret")
    @classmethod
    def not_blank(cls, value: str) -> str:
        # An empty HMAC key would make visitor tokens trivial to forge.
        if not value.strip():
            raise ValueError("must not be blank")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
