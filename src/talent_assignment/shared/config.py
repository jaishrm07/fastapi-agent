"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RetrySettings(BaseModel):
    """Retry configuration for inter-agent requests."""

    max_attempts: int = 2
    backoff_seconds: float = 0.25


class ServiceSettings(BaseModel):
    """Configuration shared by each HTTP service."""

    host: str = "0.0.0.0"
    port: int
    public_base_url: str | None = None
    timeout_seconds: float = 15.0

    @property
    def base_url(self) -> str:
        return self.public_base_url or f"http://127.0.0.1:{self.port}"


class RepositorySettings(BaseModel):
    """Repository indexing configuration."""

    source_path: str = "./data/fastapi"
    clone_url: str = "https://github.com/fastapi/fastapi.git"
    branch: str = "master"


class Neo4jSettings(BaseModel):
    """Neo4j connectivity settings."""

    enabled: bool = False
    uri: str = "bolt://neo4j:7687"
    username: str = "neo4j"
    password: str = "neo4jpassword"
    database: str = "neo4j"


class AppSettings(BaseSettings):
    """Top-level application settings."""

    environment: Literal["development", "testing", "production"] = "development"
    log_level: str = "INFO"
    graph_backend: Literal["memory", "neo4j"] = "memory"
    default_session_window: int = 8
    gateway: ServiceSettings = Field(
        default_factory=lambda: ServiceSettings(port=8000),
    )
    orchestrator: ServiceSettings = Field(
        default_factory=lambda: ServiceSettings(port=8100),
    )
    indexer: ServiceSettings = Field(
        default_factory=lambda: ServiceSettings(port=8101),
    )
    graph_query: ServiceSettings = Field(
        default_factory=lambda: ServiceSettings(port=8102),
    )
    code_analyst: ServiceSettings = Field(
        default_factory=lambda: ServiceSettings(port=8103),
    )
    memory: ServiceSettings = Field(
        default_factory=lambda: ServiceSettings(port=8104),
    )
    retry: RetrySettings = Field(default_factory=RetrySettings)
    repository: RepositorySettings = Field(default_factory=RepositorySettings)
    neo4j: Neo4jSettings = Field(default_factory=Neo4jSettings)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_nested_delimiter="__",
        extra="ignore",
    )

    def service_settings(self, service_name: str) -> ServiceSettings:
        """Return configuration for a service by name."""

        return getattr(self, service_name.replace("-", "_"))


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Load settings once per process."""

    return AppSettings()
