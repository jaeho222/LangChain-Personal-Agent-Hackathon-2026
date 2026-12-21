# API 키 없이 돌리는 오프라인 테스트: 가짜 모델 + B(김님)의 진짜 tools.py / 임시 SQLite.
# 실행: python -m pytest tests/test_agent_offline.py -q
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

import agent as agent_mod
import database
from approval import decide

EVENT = {"event_id": "E02", "type": "NEW_OPPORTUNITY", "user_id": "U01", "opportunity_id": "O01",
         "occurred_at": "2026-11-19T10:00:00+09:00", "payload": {}}
DRAFT = {"user_id": "U01", "opportunity_id": "O01", "content": "# 자기소개서 초안\nPyTorch로 강화학습 정책을 구현했습니다."}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREER_DB", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("CAREER_OUTPUT_DIR", str(tmp_path / "out"))
    database.init_db()


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def _tc(name, args, i):
    return {"name": name, "args": args, "id": f"call_{i}", "type": "tool_call"}


def _final(decision, outputs=()):
    d = {"decision": decision, "reason": "테스트 근거", "evidence": [], "user_message": "",
         "question_to_user": "", "outputs": list(outputs)}
    return AIMessage(content="정리했습니다.\n```json\n" + json.dumps(d, ensure_ascii=False) + "\n```")


def _agent(script):
    return agent_mod.build_agent(model=ScriptedModel(messages=iter(script)))


def test_read_tools_use_b_data_and_as_of():
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("check_eligibility", {"user_id": "U03", "opportunity_id": "O01",
                                                                     "as_of": "2026-11-19T10:10:00+09:00"}, 1)]),
        _final("HOLD", ["clarification"]),
    ])
    out = agent_mod.run_event(ag, {**EVENT, "event_id": "E04", "user_id": "U03"})
    assert out["status"] == "done"
    tool_msg = [m for m in out["raw"]["messages"] if m.type == "tool"][0]
    assert '"unknown"' in tool_msg.content or "'unknown'" in tool_msg.content
    assert agent_mod.successful_tool_calls(out) == ["check_eligibility"]


def test_approved_draft_is_saved_and_logged():
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("save_application_draft", DRAFT, 1)]),
        _final("ACT", ["draft"]),
    ])
    before = agent_mod.business_snapshot()
    out = agent_mod.run_event(ag, EVENT, thread_id="t-ok")
    assert out["status"] == "waiting_approval"
    assert agent_mod.business_snapshot() == before  # 승인 전에는 아무것도 저장 안 됨
    done = agent_mod.resume_event(ag, "t-ok", decide("E02", out["pending"], [{"type": "approve"}]), EVENT)
    after = agent_mod.business_snapshot()
    assert done["status"] == "done" and len(after["files"]) == 1
    row = agent_mod.to_log_row(EVENT, done, done["approval"], before, after)
    assert row["decision"] == "act" and row["approval"] == "approved"
    assert row["tool_calls"] == ["save_application_draft"] and row["outputs"] == ["draft"]
    assert row["unapproved_change"] is False


def test_edited_draft_saves_edited_content():
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("save_application_draft", DRAFT, 1)]),
        _final("ACT", ["draft"]),
    ])
    out = agent_mod.run_event(ag, EVENT, thread_id="t-edit")
    edited = {"content": "# 사용자가 고친 초안"}
    agent_mod.resume_event(ag, "t-edit", decide("E02", out["pending"], [{"type": "edit", "args": edited}]), EVENT)
    out_dir = os.environ["CAREER_OUTPUT_DIR"]
    texts = [open(os.path.join(r, f), encoding="utf-8").read() for r, _, fs in os.walk(out_dir) for f in fs]
    assert texts == ["# 사용자가 고친 초안"]


def test_rejected_write_changes_nothing():
    args = {"user_id": "U03", "opportunity_id": "O02"}
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("add_application", args, 1)]),
        _final("ACT"),
    ])
    ev = {**EVENT, "event_id": "E10", **args}
    before = agent_mod.business_snapshot()
    out = agent_mod.run_event(ag, ev, thread_id="t-no")
    done = agent_mod.resume_event(ag, "t-no", decide("E10", out["pending"], [{"type": "reject", "message": "관심 없음"}]), ev)
    after = agent_mod.business_snapshot()
    row = agent_mod.to_log_row(ev, done, done["approval"], before, after)
    assert after == before
    assert row["approval"] == "rejected" and row["tool_calls"] == [] and row["unapproved_change"] is False


def test_write_without_approval_is_blocked():
    """모델이 승인 없이 쓰기를 시도해도(래퍼 직접 호출) B가 막는다."""
    write = {fn.__name__: fn for fn in agent_mod.load_tools()}["add_application"]
    with pytest.raises(PermissionError):
        write(user_id="U01", opportunity_id="O01")


# ---- LangSmith trace: 꺼진 상태에서의 동작 (네트워크 없이) ----
LANGSMITH_VARS = ("LANGSMITH_TRACING", "LANGSMITH_API_KEY", "LANGSMITH_PROJECT",
                  "LANGCHAIN_TRACING_V2", "LANGCHAIN_API_KEY")


@pytest.fixture
def tracing_off(monkeypatch):
    for name in LANGSMITH_VARS:
        monkeypatch.delenv(name, raising=False)


class RecordingAgent:
    """invoke에 넘어온 config만 기록하는 가짜 에이전트."""

    def __init__(self):
        self.configs = []

    def invoke(self, payload, config=None):
        self.configs.append(config)
        return {"messages": []}


def test_run_and_resume_config_has_run_name_and_metadata(tracing_off):
    assert agent_mod.tracing_enabled() is False
    ag = RecordingAgent()
    agent_mod.run_event(ag, EVENT, thread_id="t-cfg")
    agent_mod.resume_event(ag, "t-cfg", {"command": None, "approved": {}, "approval": "approved"}, EVENT)
    run_cfg, resume_cfg = ag.configs
    meta = {"event_id": "E02", "user_id": "U01", "opportunity_id": "O01", "type": "NEW_OPPORTUNITY",
            "thread_id": "t-cfg"}
    assert run_cfg["run_name"] == "E02" and resume_cfg["run_name"] == "E02-resume"
    for cfg in (run_cfg, resume_cfg):
        assert cfg["configurable"] == {"thread_id": "t-cfg"}
        assert cfg["metadata"] == meta
        assert cfg["tags"] == ["topo", "NEW_OPPORTUNITY"]


def test_log_row_has_empty_trace_urls_when_tracing_off(tracing_off):
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("save_application_draft", DRAFT, 1)]),
        _final("ACT", ["draft"]),
    ])
    before = agent_mod.business_snapshot()
    out = agent_mod.run_event(ag, EVENT, thread_id="t-trace-off")
    done = agent_mod.resume_event(ag, "t-trace-off", decide("E02", out["pending"], [{"type": "approve"}]), EVENT)
    row = agent_mod.to_log_row(EVENT, done, done["approval"], before, agent_mod.business_snapshot())
    assert row["trace_urls"] == []
    assert "t-trace-off" not in agent_mod.TRACE_URLS


def test_tracing_flag_without_key_runs_like_before(tracing_off, monkeypatch):
    """LANGSMITH_TRACING=true인데 키가 없으면 trace 없이 지금과 똑같이 돈다."""
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    assert agent_mod.tracing_enabled() is False
    ag = _agent([_final("SILENT")])
    out = agent_mod.run_event(ag, EVENT, thread_id="t-nokey")
    assert out["status"] == "done" and out["decision"]["decision"] == "SILENT"
    assert agent_mod.to_log_row(EVENT, out, "none", {}, {})["trace_urls"] == []
