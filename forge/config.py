"""Typed configuration loaded from environment / .env.

Import ``settings`` from here everywhere; never hard-code model names or paths.
Swapping models is a one-line change in ``.env`` (or the defaults below).
"""

from __future__ import annotations

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="FORGE_",
        extra="ignore",
    )

    # The Anthropic SDK reads ANTHROPIC_API_KEY directly; we also accept it here
    # (no FORGE_ prefix) so config validation can surface a missing key early.
    anthropic_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("ANTHROPIC_API_KEY", "FORGE_ANTHROPIC_API_KEY"),
    )

    # Strong reasoning model for the Manager (and Plan in Phase 2).
    manager_model: str = "claude-sonnet-4-6"
    # Cheaper / faster model for narrow subagents (Build, Test).
    worker_model: str = "claude-haiku-4-5-20251001"

    data_dir: str = "./.forge_runs"
    max_total_tokens: int = 2_000_000
    max_task_attempts: int = 3


settings = Settings()
