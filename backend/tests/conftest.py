import json
import os
import uuid

TEST_URL = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://lovvy:lovvy@localhost:5432/lovvy_test")
os.environ["DATABASE_URL"] = TEST_URL
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ["LANGSMITH_TRACING"] = "false"

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import select

from agent import graph
from agent.worker import Worker
from app import approvals, runs, seed
from app.config import Settings, get_settings
from app.db import SessionLocal, engine
from app.main import app
from app.models import Approval, Base, Run, RunStep

NOW = "2026-11-20T10:00:00+09:00"


@pytest.fixture(scope="session", autouse=True)
def schema():
    # 테스트가 실수로 개발 DB를 비우지 않게 막는다.
    assert engine.url.database.endswith("_test"), "테스트 DB 이름은 _test로 끝나야 합니다"
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


@pytest.fixture(scope="session")
def checkpointer(schema):
    saver, pool = graph.open_checkpointer(TEST_URL)
    yield saver
    pool.close()


@pytest.fixture(autouse=True)
def clean(schema):
    with SessionLocal() as s:
        seed.wipe(s)
        seed.seed_people_and_postings(s)


@pytest.fixture
def session():
    with SessionLocal() as s:
        yield s


@pytest.fixture
def settings():
    return Settings(daily_budget_usd=1.0, lease_seconds=30, max_failures=3)


@pytest.fixture
def client(settings):
    app.dependency_overrides[get_settings] = lambda: settings
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---- 이벤트와 승인 도우미 ----


def event(event_id="E02", type="NEW_OPPORTUNITY", user="U01", opp="O01", at="2026-11-19T10:00:00+09:00", **payload):
    return {
        "event_id": event_id,
        "event_type": type,
        "user_id": user,
        "opportunity_id": opp,
        "occurred_at": at,
        "payload": payload,
    }


def make_run(session, **kwargs) -> Run:
    """승인만 시험할 때 쓰는 실행. 워커가 집어 가지 않게 끝난 것으로 둔다."""
    run, _ = runs.enqueue(session, **event(**{"event_id": uuid.uuid4().hex, "at": NOW, **kwargs}))
    run.status = "done"
    session.commit()
    return run


def ask(session, tool, user="U01", opp="O01", content=None, *, run=None, call=None) -> Approval:
    run = run or make_run(session, user=user, opp=opp)
    args = {"user_id": user, "opportunity_id": opp}
    if content is not None:
        args["content"] = content
    row = approvals.propose(session, run, call or uuid.uuid4().hex, tool, args)
    session.commit()
    return row


def execute(session, row: Approval, **changes):
    fields = ("run_id", "tool_call_id", "tool", "user_id", "opportunity_id", "content")
    result = approvals.execute(session, **{**{f: getattr(row, f) for f in fields}, **changes})
    session.commit()
    return result


def approved_write(session, tool, user="U01", opp="O01", content=None):
    row = ask(session, tool, user, opp, content)
    assert row.status == "pending", row.reason
    approvals.decide(session, row.id, user, "approve")
    return execute(session, row)


# ---- 정해진 답을 내는 가짜 모델 ----


class ScriptedModel(GenericFakeChatModel):
    seen_tools: list = []

    def bind_tools(self, tools, **kwargs):
        self.seen_tools.append([t["name"] if isinstance(t, dict) else t.name for t in tools])
        return self


def call(*calls, text="") -> AIMessage:
    """call(("도구", {인자}), ...)"""
    made = [{"name": n, "args": a, "id": f"call_{uuid.uuid4().hex[:8]}", "type": "tool_call"} for n, a in calls]
    return AIMessage(content=text, tool_calls=made)


def final(decision, *, outputs=(), evidence=("get_user_profile",), reason="테스트 근거", message="", question=""):
    body = {
        "decision": decision,
        "reason": reason,
        "evidence": [{"tool": t, "finding": "확인"} for t in evidence],
        "user_message": message,
        "question_to_user": question,
        "outputs": list(outputs),
    }
    return AIMessage(content=f"정리했습니다.\n```json\n{json.dumps(body, ensure_ascii=False)}\n```")


PROFILE = ("get_user_profile", {"user_id": "U01"})


@pytest.fixture
def scripted(checkpointer, settings):
    """scripted([메시지, ...]) → 그 순서로 답하는 모델을 단 워커."""

    def make(script, **kwargs) -> Worker:
        model = ScriptedModel(messages=iter(script), seen_tools=[])
        worker = Worker(checkpointer, settings, model_factory=lambda *_: model, **kwargs)
        worker.model = model
        return worker

    return make


@pytest.fixture
def rules(checkpointer, settings):
    return Worker(checkpointer, settings)


def drain(worker: Worker) -> None:
    while worker.work_once():
        pass


def steps(session, run_id, *kinds) -> list[RunStep]:
    query = select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.id)
    return list(session.scalars(query.where(RunStep.kind.in_(kinds)) if kinds else query))
