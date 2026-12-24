"""Deep Agent 조립. 쓰기 도구 앞에서 멈추는 설정(interrupt_on)과 PostgreSQL 체크포인트가 여기 있다."""

import json
from collections.abc import Callable

from deepagents import FilesystemMiddleware, GeneralPurposeSubagentProfile, HarnessProfile, create_deep_agent
from deepagents import register_harness_profile as register
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import connect
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from agent.prompts import SYSTEM_PROMPT
from agent.tools import Scope, build_tools
from agent.trace import Supervisor
from app.career import KST
from app.config import Settings
from app.models import WRITE_TOOLS, Run

SCHEMA = "langgraph"

# 하위 에이전트를 만들지 않는다. 승인 경계가 하나여야 추적할 수 있다.
register("anthropic", HarnessProfile(general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False)))


def open_checkpointer(database_url: str) -> tuple[PostgresSaver, ConnectionPool]:
    """체크포인트 표는 앱 표와 섞이지 않게 langgraph 스키마에 둔다. 앱 표의 마이그레이션은 Alembic이 맡는다."""
    url = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    with connect(url, autocommit=True) as c:
        c.execute("SELECT pg_advisory_lock(7301002)")
        c.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        c.execute(f"SET search_path TO {SCHEMA}")
        c.row_factory = dict_row
        PostgresSaver(c).setup()
    kwargs = {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
        "options": f"-c search_path={SCHEMA}",
    }
    pool = ConnectionPool(url, min_size=1, max_size=4, kwargs=kwargs, open=True)
    return PostgresSaver(pool, serde=JsonPlusSerializer(allowed_msgpack_modules=None)), pool


def interrupt_on() -> dict:
    return {name: {"allowed_decisions": ["approve", "edit", "reject"]} for name in WRITE_TOOLS}


def build_agent(
    model: BaseChatModel,
    scope: Scope,
    engine: str,
    settings: Settings,
    session_factory: Callable[[], Session],
    checkpointer: PostgresSaver,
):
    return create_deep_agent(
        model=model,
        tools=build_tools(scope, session_factory),
        system_prompt=SYSTEM_PROMPT,
        middleware=[
            FilesystemMiddleware(tools=["read_file"]),
            Supervisor(scope, engine, settings, session_factory),
        ],
        interrupt_on=interrupt_on(),
        checkpointer=checkpointer,
        name="lovvy",
    )


def event_message(run: Run) -> HumanMessage:
    when = run.occurred_at.astimezone(KST).isoformat()
    event = {
        "event_id": run.event_id,
        "type": run.event_type,
        "user_id": run.user_id,
        "opportunity_id": run.opportunity_id,
        "occurred_at": when,
        "payload": run.payload,
    }
    return HumanMessage(
        content=(
            "다음 이벤트가 발생했습니다. 처리하세요.\n"
            f"check_eligibility와 get_plan_progress의 as_of에는 이벤트 시각 {when}을 그대로 넣으세요.\n"
            + json.dumps(event, ensure_ascii=False)
        )
    )


def run_config(run: Run) -> dict:
    """LANGSMITH_TRACING을 켜면 이 이름과 태그로 추적이 올라간다. 끄면 아무 데도 보내지 않는다."""
    return {
        "configurable": {"thread_id": str(run.id)},
        "recursion_limit": 60,
        "run_name": run.event_id,
        "metadata": {
            "event_id": run.event_id,
            "user_id": run.user_id,
            "opportunity_id": run.opportunity_id,
            "type": run.event_type,
        },
        "tags": ["lovvy", run.event_type],
    }
