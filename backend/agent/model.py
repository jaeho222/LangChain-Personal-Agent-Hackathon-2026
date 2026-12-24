"""판단 모델을 고르고 비용을 계산한다. 키가 없으면 규칙 판단기로 돌아간다."""

import os

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from app.config import Settings

RULES = "rules"

# 모델별 100만 토큰당 (입력, 캐시 쓰기, 캐시 읽기, 출력) 달러. 2026-12-25 공식 가격표 기준.
# 모르는 모델은 비용 상한이 뚫리지 않도록 비싼 값으로 계산한다.
PRICES = {"claude-sonnet-5-6": (2.00, 2.50, 0.10, 10.00)}
FALLBACK_PRICE = (10.00, 12.50, 1.00, 50.00)


class TruncatedResponse(RuntimeError):
    """출력이 max_tokens에서 잘렸다. 반쪽짜리 초안이나 JSON을 성공으로 취급하지 않는다."""


def default_engine(settings: Settings) -> str:
    return settings.career_agent_model if os.getenv("ANTHROPIC_API_KEY") else RULES


def build_model(engine: str, settings: Settings) -> BaseChatModel:
    if engine == RULES:
        from agent.rules import RuleModel

        return RuleModel()
    from langchain_anthropic import ChatAnthropic

    if not os.getenv("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY가 없어요")
    return ChatAnthropic(model=engine, max_tokens=settings.max_output_tokens, max_retries=4, timeout=120)


def usage(engine: str, message: AIMessage) -> dict:
    """토큰과 비용. LangChain의 input_tokens에는 캐시로 읽고 쓴 토큰이 이미 들어 있다."""
    meta = message.usage_metadata or {}
    total, output = meta.get("input_tokens", 0), meta.get("output_tokens", 0)
    detail = meta.get("input_token_details") or {}
    read = detail.get("cache_read") or 0
    write = max(detail.get("cache_creation") or 0, sum(v or 0 for k, v in detail.items() if k.startswith("ephemeral_")))
    if engine == RULES:
        return {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "cache_read": 0}
    p_in, p_write, p_read, p_out = PRICES.get(engine, FALLBACK_PRICE)
    fresh = max(total - read - write, 0)
    cost = (fresh * p_in + write * p_write + read * p_read + output * p_out) / 1_000_000
    return {"input_tokens": total, "output_tokens": output, "cost_usd": cost, "cache_read": read}


def check_complete(message: AIMessage) -> None:
    if (message.response_metadata or {}).get("stop_reason") == "max_tokens":
        raise TruncatedResponse("모델 응답이 중간에 잘렸어요")
