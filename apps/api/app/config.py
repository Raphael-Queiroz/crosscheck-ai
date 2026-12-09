from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Configuration read from environment variables."""

    database_url: str
    session_secret: str
    turnstile_secret: str


@lru_cache
def get_settings() -> Settings:
    return Settings()
