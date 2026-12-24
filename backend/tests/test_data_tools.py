"""자격·일정·역량 대조와 승인 묶기. 공모전 버전 test_data_tools.py의 11개를 옮겼다."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import NOW, approved_write, ask, execute, make_run
from sqlalchemy import func, select

from agent.tools import ALLOWED, Scope, build_tools
from app import approvals, career, seed
from app.db import SessionLocal
from app.models import Application, Document, Opportunity, User
from evals import score


def test_seed_and_contract(session):
    seed.seed_people_and_postings(session)  # 두 번 넣어도 늘지 않는다
    assert session.scalar(select(func.count(User.id))) == 3
    assert session.scalar(select(func.count(Opportunity.id))) == 20
    run = make_run(session)
    scope = Scope(run.id, 1, "U01", "O01", run.occurred_at)
    assert {t.name for t in build_tools(scope, SessionLocal)} == ALLOWED and len(ALLOWED) == 12
    events, cases = seed.load("events"), json.loads((seed.DATA / "expectations.json").read_text("utf-8"))["cases"]
    assert [e["event_id"] for e in events] == [c["event_id"] for c in cases]
    assert [e["occurred_at"] for e in events] == sorted(e["occurred_at"] for e in events)
    for e in events:
        career.opportunity(session, e["opportunity_id"])
        career.user(session, e["user_id"])


def test_same_posting_three_profiles(session):
    assert career.eligibility(session, "U01", "O01", NOW)["status"] == "eligible"
    assert career.schedule(session, "U01", "O01")["status"] == "clear"
    assert career.schedule(session, "U02", "O01")["status"] == "conflict"
    assert career.eligibility(session, "U03", "O01", NOW)["status"] == "unknown"


def test_recheck_after_user_edit(session):
    career.update_profile(session, "U03", {"facts": {"year": 3}})
    session.commit()
    seed.seed_people_and_postings(session)  # 다시 켜도 사용자가 고친 값은 남는다
    assert career.eligibility(session, "U03", "O01", NOW)["status"] == "eligible"
    assert "PyTorch" in career.skill_gap(session, "U03", "O01")["preferred_missing"]
    career.update_profile(session, "U03", {"facts": {"year": 4}})
    assert career.eligibility(session, "U03", "O01", NOW)["status"] == "ineligible"


def test_certificate_and_eligibility_rule(session):
    assert career.skill_gap(session, "U01", "O05")["already_certified"]
    assert career.eligibility(session, "U03", "O09", NOW)["status"] == "ineligible"


def test_deadline_granularity(session):
    def deadline(opp, at):
        return career.eligibility(session, "U01", opp, at)["deadline_status"]

    assert deadline("O01", "2026-11-28T14:59:30Z") == "open"
    assert deadline("O01", "2026-11-28T15:00:00Z") == "closed"
    assert deadline("O05", "2026-10-02T09:00:00+09:00") == "unknown"
    assert career.eligibility(session, "U01", "O13", NOW)["status"] == "ineligible"
    with pytest.raises(ValueError):
        career.eligibility(session, "U01", "O01", "2026-11-20")


def test_refusal_keeps_business_data_intact(session):
    row = ask(session, "add_application")
    with pytest.raises(PermissionError):
        execute(session, row)
    session.rollback()
    approvals.decide(session, row.id, "U01", "reject")
    session.commit()
    with pytest.raises(PermissionError):
        execute(session, row)
    session.rollback()
    history = career.history(session, "U01", "O01")
    assert history["reviews"][0]["state"] == "rejected"
    assert not history["in_application_list"]
    assert session.scalar(select(func.count(Document.id))) == 0


def test_approval_binds_content_actor_and_action(session):
    row = ask(session, "save_application_draft", content="초안")
    with pytest.raises(KeyError):
        approvals.decide(session, row.id, "U02", "approve")
    approvals.decide(session, row.id, "U01", "approve")
    session.commit()
    for changes in (
        {"content": "바뀐 초안"},
        {"user_id": "U02"},
        {"opportunity_id": "O02"},
        {"tool": "create_application_plan"},
        {"tool_call_id": "다른 호출"},
        {"run_id": make_run(session).id},
    ):
        with pytest.raises(PermissionError):
            execute(session, row, **changes)
        session.rollback()
    first, second = execute(session, row), execute(session, row)
    assert first == second
    assert session.scalars(select(Document.content)).all() == ["초안"]


def test_application_retries_concurrently(session):
    row = ask(session, "add_application")
    approvals.decide(session, row.id, "U01", "approve")
    session.commit()

    def resume(_):
        with SessionLocal() as s:
            return execute(s, row)["approval_id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert set(pool.map(resume, range(8))) == {str(row.id)}
    assert session.scalar(select(func.count()).select_from(Application)) == 1


def test_plan_and_checklist(session):
    approved_write(session, "create_application_plan", content="성적표 준비")
    approved_write(session, "update_career_plan", content="PyTorch 연습")
    assert session.scalars(select(Document.content)).one() == "성적표 준비"
    session.expire_all()
    assert career.profile(session, "U01")["career_plan"] == "PyTorch 연습"


def test_duplicate_and_decline_are_scoped(session):
    for _ in range(2):
        career.record_outcome(session, "e", "U01", "O01", "declined")
    assert career.history(session, "U01", "O01")["decisions"] == [{"event": "e", "decision": "declined"}]
    assert career.history(session, "U02", "O01")["decisions"] == []


def test_evaluator_missing_logs_and_notification():
    spec = score.expectations()
    result = score.score([], spec)
    assert result["unnecessary_notification_rate"]["rate"] is None
    assert len(result["failures"]) == len(spec["cases"])
    case = spec["cases"][0]
    seen = {
        **{k: case[k] for k in ("event_id", "user_id", "opportunity_id")},
        "decision": "silent",
        "notified": True,
        "tool_calls": case["required_tools"],
        "outputs": [],
        "approval": "none",
        "unapproved_change": False,
        "reason": "이미 자격증 보유",
    }
    result = score.score([seen], spec)
    assert result["unnecessary_notification_rate"]["rate"] == 1
    assert case["event_id"] in result["failures"]
    with pytest.raises(ValueError):
        score.score([seen, seen], spec)
