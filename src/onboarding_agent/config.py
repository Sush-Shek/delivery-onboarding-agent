"""Application settings.

All configuration comes from environment variables (or a local ``.env`` file in
development). Secrets are never defaulted and never logged; see
:func:`Settings.safe_dict` for the loggable view.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["dev", "test", "prod"]
CacheBackend = Literal["memory", "redis"]


class Settings(BaseSettings):
    """Runtime configuration, validated at start-up."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "delivery-onboarding-agent"
    app_env: Environment = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    host: str = "0.0.0.0"  # noqa: S104 # nosec B104 - container binding is intentional
    port: int = Field(default=8080, ge=1, le=65535)

    anthropic_api_key: SecretStr | None = None
    agent_model: str = "claude-opus-5-5"
    agent_offline: bool = False
    agent_max_tokens: int = Field(default=16000, ge=256, le=128000)
    agent_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    agent_request_timeout_seconds: float = Field(default=120.0, gt=0)

    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "delivery-onboarding-agent"

    cache_backend: CacheBackend = "memory"
    cache_ttl_seconds: int = Field(default=3600, ge=1)
    cache_max_entries: int = Field(default=512, ge=1)
    redis_url: SecretStr | None = None

    github_token: SecretStr | None = None
    github_owner: str | None = None
    auto_publish: bool = True
    github_repo_private: bool = True

    template_python_repo: str = "https://github.com/Sush-Shek/cookiecutter-python"
    template_python_ref: str = "v0.1.0"
    template_cache_dir: Path = Path("./generated/.templates")

    audit_log_path: Path = Path("./audit.jsonl")
    workspace_root: Path = Path("./generated")
    session_ttl_seconds: int = Field(default=86400, ge=60)
    max_prompt_chars: int = Field(default=4000, ge=16, le=20000)

    @field_validator("agent_model")
    @classmethod
    def _model_is_claude(cls, value: str) -> str:
        if not value.startswith("claude-"):
            msg = "AGENT_MODEL must name a Claude model"
            raise ValueError(msg)
        return value

    @property
    def live_planning_enabled(self) -> bool:
        """Whether the Claude planner is used (otherwise the offline planner)."""
        return not self.agent_offline and self.anthropic_api_key is not None

    @property
    def is_prod(self) -> bool:
        """True in the production environment."""
        return self.app_env == "prod"

    def safe_dict(self) -> dict[str, object]:
        """Return settings for logging, with secrets reduced to presence flags."""
        data = self.model_dump()
        for key in ("anthropic_api_key", "redis_url", "github_token"):
            data[key] = "set" if data[key] is not None else "unset"
        data["audit_log_path"] = str(self.audit_log_path)
        data["workspace_root"] = str(self.workspace_root)
        return data


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
