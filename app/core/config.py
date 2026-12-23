from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite:///./cloudops.db"
    redis_url: str | None = None
    app_env: str | None = None
    dev_auth_secret: str | None = None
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
