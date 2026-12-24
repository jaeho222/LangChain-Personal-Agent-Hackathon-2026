"""모델과 도구 호출을 감싸는 미들웨어. 허용 목록, 비용 상한, 실행 기록이 여기 걸려 있다."""

import json
import time
from collections.abc import Callable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy.orm import Session

from agent.model import RULES, check_complete, usage
from agent.tools import ALLOWED, Scope
from app import runs
from app.config import Settings
from app.models import RunStep


class BudgetExceeded(Exception):
    """오늘 쓸 수 있는 모델 비용을 다 썼다. 다시 시도해도 같으므로 재시도하지 않는다."""


def text_of(message) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict))


def _name(tool) -> str | None:
    return tool.get("name") if isinstance(tool, dict) else getattr(tool, "name", None)


class Supervisor(AgentMiddleware):
    def __init__(self, scope: Scope, engine: str, settings: Settings, session_factory: Callable[[], Session]):
        super().__init__()
        self.scope, self.engine, self.settings, self.session_factory = scope, engine, settings, session_factory

    def _record(self, kind: str, name: str, started: float, *, ok: bool = True, **fields) -> None:
        with self.session_factory() as s:
            s.add(
                RunStep(
                    run_id=self.scope.run_id,
                    attempt=self.scope.attempt,
                    kind=kind,
                    name=name,
                    ok=ok,
                    latency_ms=round((time.monotonic() - started) * 1000),
                    **fields,
                )
            )
            s.commit()

    def wrap_model_call(self, request, handler):
        with self.session_factory() as s:
            if self.engine != RULES and runs.spent_today(s) >= self.settings.daily_budget_usd:
                raise BudgetExceeded
            runs.heartbeat(s, self.scope.run_id, self.scope.attempt, self.settings.lease_seconds)
        # deepagents가 기본으로 붙이는 파일·하위 에이전트 도구는 모델에게 보이지 않게 한다.
        request = request.override(tools=[t for t in request.tools if _name(t) in ALLOWED])
        started = time.monotonic()
        try:
            response = handler(request)
        except Exception as error:
            self._record("model", self.engine, started, ok=False, detail={"error": type(error).__name__})
            raise
        message = next(m for m in reversed(response.result) if isinstance(m, AIMessage))
        used = usage(self.engine, message)
        cache_read = used.pop("cache_read")
        stop = (message.response_metadata or {}).get("stop_reason")
        self._record(
            "model",
            self.engine,
            started,
            ok=stop != "max_tokens",
            detail={"calls": [c["name"] for c in message.tool_calls], "cache_read": cache_read, "stop": stop},
            **used,
        )
        check_complete(message)
        return response

    def wrap_tool_call(self, request, handler):
        call = request.tool_call
        name, args = call["name"], call["args"]
        started = time.monotonic()

        def refuse(reason: str, kind: str) -> ToolMessage:
            self._record(kind, name, started, ok=False, detail={"args": args, "reason": reason})
            return ToolMessage(content=reason, name=name, tool_call_id=call["id"], status="error")

        if name not in ALLOWED:
            return refuse("허용되지 않은 도구예요", "blocked")
        try:
            message = handler(request)
        except PermissionError as error:
            return refuse(str(error), "blocked")
        except (ValueError, KeyError) as error:
            return refuse(str(error.args[0]) if error.args else "잘못된 요청이에요", "tool")
        ok = getattr(message, "status", "success") != "error"
        self._record("tool", name, started, ok=ok, detail={"args": args, "result": _result(message)})
        return message


def _result(message) -> object:
    text = text_of(message)
    try:
        return json.loads(text)
    except ValueError:
        return text[:2000]
