"""준비 일정 단계. 공모전 버전 test_plan_steps.py의 8개를 옮기고 미리보기 검사를 더했다."""

import pytest
from conftest import approved_write, ask, call, drain, event, final, steps
from sqlalchemy import select

from app import approvals, career, runs
from app.models import Approval

PLAN = """# O01 지원 준비
- [ ] 2026-11-21 성적증명서 발급
- [ ] 2026-11-23 연구계획서 초안
- [ ] 2026-11-26 지도교수 추천 요청
- [ ] 2026-11-28 지원서 최종 제출
메모: 이 줄은 단계가 아니다."""
AS_OF = "2026-11-24T09:00:00+09:00"
MOVE = "2026-11-21 성적증명서 발급 -> 2026-11-24\n2026-11-23 연구계획서 초안 -> 2026-11-25"


def progress(session):
    session.expire_all()
    return career.plan_progress(session, "U01", "O01", AS_OF)


def test_approved_plan_saves_dated_steps_and_fixes_submission(session):
    assert progress(session)["steps"] == []
    approved_write(session, "create_application_plan", content=PLAN)
    saved = progress(session)["steps"]
    assert [(s["date"], s["text"]) for s in saved] == [
        ("2026-11-21", "성적증명서 발급"),
        ("2026-11-23", "연구계획서 초안"),
        ("2026-11-26", "지도교수 추천 요청"),
        ("2026-11-28", "지원서 최종 제출"),
    ]
    assert [s["fixed"] for s in saved] == [False, False, False, True]
    assert not any(s["done"] for s in saved)


def test_plan_without_dates_saves_document_only(session):
    approved_write(session, "create_application_plan", content="성적표 준비")
    assert progress(session)["steps"] == []


def test_unapproved_plan_saves_no_steps(session):
    ask(session, "create_application_plan", content=PLAN)
    assert progress(session)["steps"] == []


def test_progress_reports_overdue_and_user_checks_done(session):
    approved_write(session, "create_application_plan", content=PLAN)
    seen = progress(session)
    assert [s["text"] for s in seen["overdue"]] == ["성적증명서 발급", "연구계획서 초안"]
    assert seen["submission_date"] == "2026-11-28"
    assert (seen["completed"], seen["total"]) == (0, 4)

    first = seen["overdue"][0]["step_id"]
    career.set_step_done(session, "U01", first, True)
    session.commit()
    seen = progress(session)
    assert [s["text"] for s in seen["overdue"]] == ["연구계획서 초안"] and seen["completed"] == 1
    with pytest.raises(KeyError):  # 다른 사용자의 단계는 체크할 수 없다
        career.set_step_done(session, "U02", first, True)
    with pytest.raises(ValueError):
        career.set_step_done(session, "U01", first, "yes")
    with pytest.raises(ValueError):  # 시간대가 없는 시각
        career.plan_progress(session, "U01", "O01", "2026-11-24")


@pytest.mark.parametrize(
    "bad",
    [
        "2026-11-28 지원서 최종 제출 -> 2026-11-27",
        "2026-11-23 연구계획서 초안 -> 2026-11-29",
        "2026-11-22 없는 단계 -> 2026-11-25",
        "연구계획서 초안을 미뤄주세요",
    ],
)
def test_impossible_reschedule_never_reaches_the_user(session, bad):
    approved_write(session, "create_application_plan", content=PLAN)
    row = ask(session, "reschedule_plan", content=bad)
    assert row.status == "blocked" and row.reason
    with pytest.raises(KeyError):  # 막힌 제안은 승인할 수 없다
        approvals.decide(session, row.id, "U01", "approve")


def test_reschedule_needs_approval_and_keeps_submission_date(session):
    approved_write(session, "create_application_plan", content=PLAN)
    approved_write(session, "reschedule_plan", content="2026-11-23 연구계획서 초안 -> 2026-11-25")
    dates = {s["text"]: s["date"] for s in progress(session)["steps"]}
    assert dates["연구계획서 초안"] == "2026-11-25"
    assert dates["지원서 최종 제출"] == "2026-11-28"


def test_invalid_edit_cannot_be_approved_but_can_be_rejected(session):
    approved_write(session, "create_application_plan", content=PLAN)
    row = ask(session, "reschedule_plan", content=MOVE)
    with pytest.raises(ValueError):
        approvals.decide(session, row.id, "U01", "edit", "2026-11-28 지원서 최종 제출 -> 2026-12-01")
    session.rollback()
    assert approvals.decide(session, row.id, "U01", "reject", reason="안 돼요")[0].status == "rejected"


def test_plan_after_deadline_is_blocked(session):
    row = ask(session, "create_application_plan", content="- [ ] 2026-11-30 지원서 제출")
    assert row.status == "blocked" and "마감" in row.reason


def test_preview_shows_only_what_changes(session):
    approved_write(session, "create_application_plan", content=PLAN)
    seen = approvals.preview(session, "reschedule_plan", "U01", "O01", MOVE)
    assert [(r["kind"], r["before"], r["after"]) for r in seen["rows"]][:3] == [
        ("move", "2026-11-21", "2026-11-24"),
        ("move", "2026-11-23", "2026-11-25"),
        ("keep", "2026-11-26", "2026-11-26"),
    ]
    replaced = approvals.preview(session, "create_application_plan", "U01", "O01", "- [ ] 2026-11-28 지원서 최종 제출")
    assert [r["kind"] for r in replaced["rows"]] == ["remove", "remove", "remove", "keep"]
    assert progress(session)["total"] == 4  # 미리보기는 아무것도 바꾸지 않는다


OVERDUE = event("P01", "PLAN_OVERDUE", at=AS_OF)
KEY = {"user_id": "U01", "opportunity_id": "O01"}


def overdue_worker(session, scripted):
    approved_write(session, "create_application_plan", content=PLAN)
    run, _ = runs.enqueue(session, **OVERDUE)
    worker = scripted(
        [
            call(("get_plan_progress", {**KEY, "as_of": AS_OF})),
            call(("reschedule_plan", {**KEY, "content": MOVE})),
            final("ACT", evidence=["get_plan_progress"]),
        ]
    )
    drain(worker)
    session.refresh(run)
    assert run.status == "waiting_approval"
    assert len(progress(session)["overdue"]) == 2  # 승인 전에는 그대로
    return worker, run, session.scalar(select(Approval).where(Approval.run_id == run.id))


@pytest.mark.parametrize("action, overdue, called", [("approve", 0, True), ("reject", 2, False)])
def test_plan_overdue_moves_steps_only_after_approval(session, scripted, action, overdue, called):
    worker, run, row = overdue_worker(session, scripted)
    approvals.decide(session, row.id, "U01", action)
    runs.resume_if_answered(session, run.id)
    session.commit()
    drain(worker)
    session.refresh(run)
    assert run.status == "done" and run.decision == "act"
    assert len(progress(session)["overdue"]) == overdue
    names = [s.name for s in steps(session, run.id, "tool") if s.ok]
    assert names == ["get_plan_progress"] + ["reschedule_plan"] * called
