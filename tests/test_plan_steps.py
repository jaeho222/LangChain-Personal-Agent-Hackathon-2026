# 준비 일정 단계(plan_steps) 오프라인 테스트: API 키 없이 임시 SQLite로 돈다.
# 실행: python -m pytest tests/test_plan_steps.py -q
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

import agent as agent_mod
import database
import tools
from approval import decide

PLAN = """# O01 지원 준비
- [ ] 2026-11-21 성적증명서 발급
- [ ] 2026-11-23 연구계획서 초안
- [ ] 2026-11-26 지도교수 추천 요청
- [ ] 2026-11-28 지원서 최종 제출
메모: 이 줄은 단계가 아니다."""
AS_OF = "2026-11-24T09:00:00+09:00"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREER_DB", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("CAREER_OUTPUT_DIR", str(tmp_path / "out"))
    database.init_db()


def _approved_write(tool, user, opp, content, event="ev"):
    rid = database.propose(event, user, opp, tool, content)
    database.review(rid, user, approved=True)
    with tools.approved_call(rid):
        return getattr(tools, tool)(user, opp, content)


def _steps(user="U01", opp="O01"):
    return tools.get_plan_progress(user, opp, AS_OF)["steps"]


def test_approved_plan_saves_dated_steps_and_fixes_submission():
    assert _steps() == []
    _approved_write("create_application_plan", "U01", "O01", PLAN)
    steps = _steps()
    assert [(s["date"], s["text"]) for s in steps] == [
        ("2026-11-21", "성적증명서 발급"), ("2026-11-23", "연구계획서 초안"),
        ("2026-11-26", "지도교수 추천 요청"), ("2026-11-28", "지원서 최종 제출")]
    assert [s["fixed"] for s in steps] == [False, False, False, True]
    assert not any(s["done"] for s in steps)


def test_plan_without_dates_keeps_old_behavior():
    _approved_write("create_application_plan", "U01", "O01", "성적표 준비")
    assert _steps() == []


def test_unapproved_plan_saves_no_steps():
    database.propose("ev", "U01", "O01", "create_application_plan", PLAN)
    with pytest.raises(PermissionError):
        tools.create_application_plan("U01", "O01", PLAN)
    assert _steps() == []


def test_progress_reports_overdue_and_user_checks_done():
    _approved_write("create_application_plan", "U01", "O01", PLAN)
    progress = tools.get_plan_progress("U01", "O01", AS_OF)
    assert [s["text"] for s in progress["overdue"]] == ["성적증명서 발급", "연구계획서 초안"]
    assert progress["submission_date"] == "2026-11-28"
    assert (progress["completed"], progress["total"]) == (0, 4)

    first = progress["overdue"][0]["step_id"]
    database.set_step_done("U01", "O01", first, True)
    progress = tools.get_plan_progress("U01", "O01", AS_OF)
    assert [s["text"] for s in progress["overdue"]] == ["연구계획서 초안"]
    assert progress["completed"] == 1
    # 다른 사용자의 단계는 체크할 수 없다.
    with pytest.raises(KeyError):
        database.set_step_done("U02", "O01", first, True)
    with pytest.raises(ValueError):
        database.set_step_done("U01", "O01", first, "yes")
    # as_of는 시간대가 필요하다(check_eligibility와 같은 규칙).
    with pytest.raises(ValueError):
        tools.get_plan_progress("U01", "O01", "2026-11-24")


def test_reschedule_needs_approval_and_keeps_submission_date():
    _approved_write("create_application_plan", "U01", "O01", PLAN)
    move = "2026-11-23 연구계획서 초안 -> 2026-11-25"
    # 승인 없이 실행하면 막힌다.
    with pytest.raises(PermissionError):
        tools.reschedule_plan("U01", "O01", move)
    # 제출일 단계는 못 옮기고, 제출일 뒤로도 못 옮긴다. 승인 요청 단계에서 거부된다.
    for bad in ["2026-11-28 지원서 최종 제출 -> 2026-11-27",
                "2026-11-23 연구계획서 초안 -> 2026-11-29",
                "2026-11-22 없는 단계 -> 2026-11-25",
                "연구계획서 초안을 미뤄주세요"]:
        with pytest.raises(ValueError):
            database.propose("ev2", "U01", "O01", "reschedule_plan", bad)
    _approved_write("reschedule_plan", "U01", "O01", move, event="ev2")
    dates = {s["text"]: s["date"] for s in _steps()}
    assert dates["연구계획서 초안"] == "2026-11-25"
    assert dates["지원서 최종 제출"] == "2026-11-28"


def test_invalid_reschedule_cannot_be_approved_but_can_be_rejected():
    _approved_write("create_application_plan", "U01", "O01", PLAN)
    pending = [{"name": "reschedule_plan", "description": "",
                "args": {"user_id": "U01", "opportunity_id": "O01",
                         "content": "2026-11-28 지원서 최종 제출 -> 2026-12-01"}}]
    with pytest.raises(ValueError):
        decide("ev3", pending, [{"type": "approve"}])
    assert decide("ev3", pending, [{"type": "reject", "message": "안 돼요"}])["approval"] == "rejected"


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def _tc(name, args, i):
    return {"name": name, "args": args, "id": f"call_{i}", "type": "tool_call"}


def _final(decision, outputs=()):
    d = {"decision": decision, "reason": "밀린 단계 재조정", "evidence": [], "user_message": "",
         "question_to_user": "", "outputs": list(outputs)}
    return AIMessage(content="정리했습니다.\n```json\n" + json.dumps(d, ensure_ascii=False) + "\n```")


PLAN_OVERDUE = {"event_id": "P01", "type": "PLAN_OVERDUE", "user_id": "U01", "opportunity_id": "O01",
                "occurred_at": AS_OF, "payload": {}}
MOVE = {"user_id": "U01", "opportunity_id": "O01",
        "content": "2026-11-21 성적증명서 발급 -> 2026-11-24\n2026-11-23 연구계획서 초안 -> 2026-11-25"}


def _agent():
    return agent_mod.build_agent(model=ScriptedModel(messages=iter([
        AIMessage(content="", tool_calls=[_tc("get_plan_progress", {"user_id": "U01", "opportunity_id": "O01",
                                                                    "as_of": AS_OF}, 1)]),
        AIMessage(content="", tool_calls=[_tc("reschedule_plan", MOVE, 2)]),
        _final("ACT"),
    ])))


def test_plan_overdue_event_moves_steps_only_after_approval():
    assert {"get_plan_progress", "reschedule_plan"} <= {fn.__name__ for fn in agent_mod.load_tools()}
    _approved_write("create_application_plan", "U01", "O01", PLAN)
    ag = _agent()
    before = agent_mod.business_snapshot()
    out = agent_mod.run_event(ag, PLAN_OVERDUE, thread_id="t-plan")
    assert out["status"] == "waiting_approval" and out["pending"][0]["name"] == "reschedule_plan"
    assert agent_mod.business_snapshot() == before  # 승인 전에는 그대로
    done = agent_mod.resume_event(ag, "t-plan", decide("P01", out["pending"], [{"type": "approve"}]), PLAN_OVERDUE)
    after = agent_mod.business_snapshot()
    assert done["status"] == "done"
    assert [s["text"] for s in tools.get_plan_progress("U01", "O01", AS_OF)["overdue"]] == []
    row = agent_mod.to_log_row(PLAN_OVERDUE, done, done["approval"], before, after)
    assert row["tool_calls"] == ["get_plan_progress", "reschedule_plan"]
    assert row["approval"] == "approved" and row["unapproved_change"] is False


def test_plan_overdue_rejected_changes_nothing():
    _approved_write("create_application_plan", "U01", "O01", PLAN)
    ag = _agent()
    before = agent_mod.business_snapshot()
    out = agent_mod.run_event(ag, PLAN_OVERDUE, thread_id="t-plan-no")
    choice = [{"type": "reject", "message": "그냥 둘게요"}]
    done = agent_mod.resume_event(ag, "t-plan-no", decide("P01", out["pending"], choice), PLAN_OVERDUE)
    assert agent_mod.business_snapshot() == before
    assert done["approval"] == "rejected"
    assert agent_mod.successful_tool_calls(done) == ["get_plan_progress"]
