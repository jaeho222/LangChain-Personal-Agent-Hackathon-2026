from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://lovvy:lovvy@localhost:5432/lovvy"

    # 하루 LLM 지출이 이 금액에 닿으면 모델을 더 부르지 않는다.
    daily_budget_usd: float = 1.0
    career_agent_model: str = "claude-sonnet-5-6"
    max_output_tokens: int = 8000

    # 가상 사용자 데모를 "처음 상태로" 되돌리는 버튼. 실제 사용자를 받기 전에 끈다.
    demo_mode: bool = True

    lease_seconds: int = 180
    max_failures: int = 3
    poll_seconds: float = 1.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
