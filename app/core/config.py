from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite:///./cloudops.db"
    redis_url: str | None = None
    app_env: str | None = None
    dev_auth_secret: str | None = None
    auth_mode: Literal["dev", "entra"] = "dev"
    demo_seed_users: bool = False
    cors_allowed_origins: list[str] = Field(default_factory=list)
    entra_issuer: str | None = None
    entra_audience: str | None = None
    entra_jwks_url: str | None = None
    entra_tenant_map: dict[str, int] = Field(default_factory=dict)
    entra_reader_role: str = "CloudOps.Reader"
    entra_cloud_admin_role: str = "CloudOps.CloudAdmin"
    entra_approval_admin_role: str = "CloudOps.ApprovalAdmin"
    rate_limit: int = Field(default=120, gt=0)
    rate_limit_window: int = Field(default=60, gt=0)
    ai_provider: str = "mock"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-4-5-20250929"
    foundry_endpoint: str | None = None
    foundry_api_key: str | None = None
    foundry_deployment: str | None = None
    agent_max_seconds: float = 60.0
    agent_max_tool_calls: int = 12
    agent_max_tokens: int = 20000
    investigation_sse_poll_interval: float = Field(default=1.0, gt=0)
    cloud_provider: Literal["simulation", "azure", "aws"] = "simulation"
    azure_subscription_id: str | None = None
    aws_region: str | None = None

    @field_validator("cors_allowed_origins")
    @classmethod
    def no_wildcard_origins(cls, value: list[str]) -> list[str]:
        if any("*" in origin for origin in value):
            raise ValueError("CORS origins must not contain wildcards")
        return value

    @field_validator("entra_tenant_map")
    @classmethod
    def unique_local_tenants(cls, value: dict[str, int]) -> dict[str, int]:
        if any(not key or tenant <= 0 for key, tenant in value.items()):
            raise ValueError("Entra tenant mappings must have nonempty IDs and positive tenants")
        if len(set(value.values())) != len(value):
            raise ValueError("Each Entra tenant must map to a distinct local tenant")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
