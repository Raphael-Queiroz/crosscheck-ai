import threading
from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

# Maximum value of Postgres `int` (int4), the column type of `usage_counter.count`.
POSTGRES_INT_MAX = 2_147_483_647


class IndexingSettings(BaseSettings):
    """Chunking and file-storage settings shared by the API and seed (D-027)."""

    chunk_chars: int = 1000
    chunk_overlap: int = 150
    data_dir: Path = Path("/data")

    @field_validator("data_dir", mode="before")
    @classmethod
    def data_dir_not_blank(cls, value: object) -> object:
        # A blank value or Path("") would silently mean the working directory.
        if isinstance(value, str | Path) and str(value).strip() in ("", "."):
            raise ValueError("must not be blank")
        return value

    @field_validator("chunk_chars")
    @classmethod
    def positive_chunk_chars(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be positive")
        return value

    @model_validator(mode="after")
    def valid_chunk_overlap(self) -> Self:
        if self.chunk_overlap < 0 or self.chunk_overlap >= self.chunk_chars:
            raise ValueError("chunk_overlap must be >= 0 and < chunk_chars")
        return self


class Settings(IndexingSettings):
    """Configuration read from environment variables."""

    database_url: str
    session_secret: str
    turnstile_secret: str
    visitor_token_ttl_hours: int
    retrieval_top_k: int = 8
    retrieval_candidates: int = 30
    retrieval_rrf_k: int = 60
    retrieval_min_similarity: float | None = Field(
        default=0.60, ge=-1.0, le=1.0, allow_inf_nan=False
    )
    question_max_chars: int = 500
    sbx_max_files: int = 5
    sbx_max_file_mb: int = 10
    sbx_max_pages_per_file: int = 40
    sbx_max_pages_total: int = 100
    sbx_max_chars_per_page: int = 6000
    sbx_max_chars_total: int = 300000
    sbx_ttl_hours: int = 24
    sbx_parse_timeout_seconds: float = Field(
        default=20, gt=0, le=threading.TIMEOUT_MAX, allow_inf_nan=False
    )
    global_upload_chars_per_day: int = Field(default=5_000_000, gt=0, le=POSTGRES_INT_MAX)
    eval_results_dir: Path = Path("/eval-results")

    @field_validator("eval_results_dir", mode="before")
    @classmethod
    def eval_results_dir_not_blank(cls, value: object) -> object:
        # A blank value or "." would silently mean the working directory (D-040).
        if isinstance(value, str | Path):
            stripped = str(value).strip()
            if stripped in ("", ".") or Path(stripped) == Path("."):
                raise ValueError("must not be blank")
        return value

    @field_validator("retrieval_min_similarity", mode="before")
    @classmethod
    def blank_similarity_uses_default(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number")
        if isinstance(value, str) and not value.strip():
            return cls.model_fields["retrieval_min_similarity"].default
        return value

    @field_validator("retrieval_min_similarity", mode="after")
    @classmethod
    def minus_one_disables_similarity(cls, value: float | None) -> float | None:
        # -1 turns the evidence check off (D-033).
        return None if value == -1.0 else value

    @field_validator(
        "sbx_max_files",
        "sbx_max_file_mb",
        "sbx_max_pages_per_file",
        "sbx_max_pages_total",
        "sbx_max_chars_per_page",
        "sbx_max_chars_total",
        "sbx_ttl_hours",
        "sbx_parse_timeout_seconds",
        "global_upload_chars_per_day",
        mode="before",
    )
    @classmethod
    def reject_bool_sandbox_limits(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value

    @field_validator("session_secret", "turnstile_secret")
    @classmethod
    def not_blank(cls, value: str) -> str:
        # An empty HMAC key would make visitor tokens trivial to forge.
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator(
        "visitor_token_ttl_hours",
        "retrieval_top_k",
        "retrieval_candidates",
        "retrieval_rrf_k",
        "question_max_chars",
        "sbx_max_files",
        "sbx_max_file_mb",
        "sbx_max_pages_per_file",
        "sbx_max_pages_total",
        "sbx_max_chars_per_page",
        "sbx_max_chars_total",
        "sbx_ttl_hours",
    )
    @classmethod
    def positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be positive")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()


class WorkerSettings(BaseSettings):
    """Settings used only by the API's background ingestion worker thread (D-037)."""

    database_url_maintenance: str = Field(repr=False)
    worker_poll_seconds: float = Field(
        default=2, gt=0, le=threading.TIMEOUT_MAX, allow_inf_nan=False
    )

    @field_validator("database_url_maintenance")
    @classmethod
    def maintenance_url_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("worker_poll_seconds", mode="before")
    @classmethod
    def reject_bool_poll_seconds(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value


@lru_cache
def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()
