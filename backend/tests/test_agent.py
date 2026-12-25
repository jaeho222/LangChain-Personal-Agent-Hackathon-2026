"""LangGraph 실행, 승인 대기와 재개, 기록. 공모전 버전 test_agent_offline.py에서 옮기고 더했다.

LangSmith 링크를 로그에 적던 2개는 그 기능과 함께 뺐다.
"""

import threading
import uuid

import pytest
from conftest import PROFILE, TEST_URL, call, drain, event, final, steps
from langchain_core.messages import AIMessage
from sqlalchemy import func, select, text

from agent import graph
from agent.model import PRICES, usage
from agent.worker import Worker, called_tools
from app import approvals, career, runs
from app.db import SessionLocal
from app.models import Approval, Document, Outcome, Run, RunStep

KEY = {"user_id": "U01", "opportunity_id": "O01"}
DRAFT = ("save_application_draft", {**KEY, "content": "# 자기소개서 초안\nPyTorch로 강화학습 정책을 구현했습니다."})


def start(session, worker, **kw) -> Run:
    run, _ = runs.enqueue(session, **event(**kw))
    drain(worker)
    session.refresh(run)
    return run


def pending(session, run) -> Approval:
    return session.scalars(select(Approval).where(Approval.run_id == run.id, Approval.status == "pending")).one()


def answer(session, run, action, content=None, reason=""):
    row = pending(session, run)
    approvals.decide(session, row.id, run.user_id, action, content, reason)
    assert runs.resume_if_answered(session, run.id)
    session.commit()


def documents(session):
    return session.scalars(select(Document.content)).all()


# ---- 공모전 버전의 뜻을 그대로 ----


def test_read_tools_use_seed_data_and_event_time(session, scripted):
    key = {"user_id": "U03", "opportunity_id": "O01"}
    worker = scripted(
        [
            call(("check_eligibility", {**key, "as_of": "2025-01-01T00:00:00+09:00"})),  # 이벤트 시각이 아니다
            call(("check_eligibility", {**key, "as_of": "2026-11-19T10:00:00+09:00"})),
            final("HOLD", outputs=["clarification"], evidence=["check_eligibility"]),
        ]
    )
    run = start(session, worker, event_id="E04", user="U03")
    wrong, right = steps(session, run.id, "tool")
    assert not wrong.ok and right.detail["result"]["status"] == "unknown"
    assert run.decision == "hold" and run.outputs == ["clarification"]
    assert "학년" in run.question  # 모델이 질문을 빠뜨리면 코드가 확인할 조건으로 채운다
    assert called_tools(session, run.id) == ["check_eligibility"]


def test_approved_draft_is_saved_and_logged(session, scripted):
    worker = scripted([call(PROFILE), call(DRAFT, text="초안을 준비했어요."), final("ACT", outputs=["draft"])])
    run = start(session, worker)
    assert run.status == "waiting_approval" and run.note == "초안을 준비했어요."
    assert documents(session) == []
    answer(session, run, "approve")
    drain(worker)
    session.refresh(run)
    assert run.status == "done" and run.decision == "act" and run.outputs == ["draft"]
    assert documents(session) == [DRAFT[1]["content"]]
    assert called_tools(session, run.id) == ["get_user_profile", "save_application_draft"]


def test_edited_draft_saves_edited_content(session, scripted):
    worker = scripted([call(PROFILE), call(DRAFT), final("ACT", outputs=["draft"])])
    run = start(session, worker)
    answer(session, run, "edit", "# 사용자가 고친 초안")
    drain(worker)
    session.refresh(run)
    assert run.status == "done"
    assert documents(session) == ["# 사용자가 고친 초안"]


def test_rejected_write_changes_nothing(session, scripted):
    key = {"user_id": "U03", "opportunity_id": "O02"}
    script = [call(("get_user_profile", {"user_id": "U03"})), call(("add_application", key)), final("ACT")]
    worker = scripted(script)
    run = start(session, worker, event_id="E10", user="U03", opp="O02", at="2026-12-11T09:00:00+09:00")
    answer(session, run, "reject", reason="관심 없음")
    drain(worker)
    session.refresh(run)
    assert run.status == "done"
    assert not career.history(session, "U03", "O02")["in_application_list"]
    assert called_tools(session, run.id) == ["get_user_profile"]


def test_run_config_carries_names_for_langsmith(session):
    run, _ = runs.enqueue(session, **event())
    config = graph.run_config(run)
    assert config["run_name"] == "E02" and config["tags"] == ["lovvy", "NEW_OPPORTUNITY"]
    assert config["metadata"] == {"event_id": "E02", "type": "NEW_OPPORTUNITY", **KEY}
    assert config["configurable"] == {"thread_id": str(run.id)}


# ---- 꺼졌다 켜져도 이어진다 ----


def test_waiting_approval_survives_a_restart(session, scripted, settings):
    """대기 중에 워커가 꺼지고, 연결도 모델도 새로 만든 워커가 이어받는다."""
    run = start(session, scripted([call(PROFILE), call(DRAFT)]))
    answer(session, run, "approve")

    saver, pool = graph.open_checkpointer(TEST_URL)
    after = scripted([final("ACT", outputs=["draft"])])  # 앞의 두 답을 다시 만들지 않는다
    drain(Worker(saver, settings, model_factory=lambda *_: after.model))
    pool.close()
    session.refresh(run)
    assert run.status == "done" and run.attempts == 2
    assert len(documents(session)) == 1


def test_crash_right_after_saving_does_not_save_twice(session, scripted, monkeypatch):
    """저장은 끝났는데 체크포인트를 남기기 전에 죽은 경우. 도구가 다시 불려도 문서는 하나다."""
    worker = scripted([call(PROFILE), call(DRAFT), final("ACT", outputs=["draft"])])
    run = start(session, worker)
    answer(session, run, "approve")

    real, calls = approvals.execute, []

    def dies_once(*args, **kwargs):
        result = real(*args, **kwargs)
        args[0].commit()
        calls.append(result)
        if len(calls) == 1:
            raise SystemError("전원 꺼짐")
        return result

    monkeypatch.setattr(approvals, "execute", dies_once)
    drain(worker)
    session.refresh(run)
    assert run.status == "queued" and run.failures == 1
    session.execute(text("UPDATE runs SET run_after = now()"))
    session.commit()
    drain(worker)
    session.refresh(run)
    assert run.status == "done" and len(calls) == 2 and calls[0] == calls[1]
    assert len(documents(session)) == 1


def test_dead_worker_is_replaced_and_cannot_write_late(session, scripted):
    run, _ = runs.enqueue(session, **event())
    dead = runs.claim_next(session, lease_seconds=30, max_failures=3)
    assert runs.claim_next(session, lease_seconds=30, max_failures=3) is None
    session.execute(text("UPDATE runs SET lease_until = now() - interval '1 second'"))
    session.commit()
    worker = scripted([call(PROFILE), final("SILENT")])
    drain(worker)
    session.refresh(run)
    assert run.status == "done" and run.attempts == 2
    with pytest.raises(runs.LostLease):
        runs.lock_owned(session, run.id, dead.attempts)
    with pytest.raises(runs.LostLease):
        runs.fail(session, run.id, dead.attempts, "늦은 실패", retry=True, max_failures=3)


def test_crash_loop_ends_as_failed(session):
    run, _ = runs.enqueue(session, **event())
    for _ in range(3):
        runs.claim_next(session, lease_seconds=30, max_failures=3)
        session.execute(text("UPDATE runs SET lease_until = now() - interval '1 second' WHERE status = 'running'"))
        session.commit()
    assert runs.claim_next(session, lease_seconds=30, max_failures=3) is None
    session.refresh(run)
    assert run.status == "failed" and "다시 시도" in run.error


# ---- 여러 사용자, 동시 실행 ----


def test_users_run_in_parallel_but_one_user_runs_in_order(session):
    for i, user in enumerate(["U01", "U01", "U02", "U03"]):
        runs.enqueue(session, **event(f"P{i}", user=user))

    def claim():
        with SessionLocal() as s:
            return runs.claim_next(s, lease_seconds=30, max_failures=3)

    claimed, lock = [], threading.Lock()

    def work():
        run = claim()
        with lock:
            claimed.append(run and (run.user_id, run.event_id))

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(c for c in claimed if c) == [("U01", "P0"), ("U02", "P2"), ("U03", "P3")]


def test_resumed_run_and_crashed_run_do_not_block_each_other(session, scripted):
    first = start(session, scripted([call(PROFILE), call(DRAFT)]))
    runs.enqueue(session, **event("E99", opp="O16"))
    assert runs.claim_next(session, lease_seconds=30, max_failures=3).event_id == "E99"
    answer(session, first, "approve")
    session.execute(text("UPDATE runs SET lease_until = now() - interval '1 second' WHERE event_id = 'E99'"))
    session.commit()
    assert runs.claim_next(session, lease_seconds=30, max_failures=3).event_id == "E99"


def test_two_workers_finish_everything_once(session, rules, checkpointer, settings):
    from app import seed

    for e in seed.load("events")[:5]:
        seed.receive(session, e)
    threads = [threading.Thread(target=drain, args=(Worker(checkpointer, settings),)) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    drain(rules)
    found = dict(session.execute(select(Run.event_id, Run.decision)).all())
    assert found == {"E01": "silent", "E02": None, "E03": "silent", "E04": "hold", "E05": "silent"}
    assert session.scalar(select(func.count()).select_from(Approval)) == 1
    assert session.scalar(select(func.count()).select_from(Outcome)) == 4


# ---- 답 읽기, 비용 ----


def test_unreadable_answer_is_asked_once_more(session, scripted):
    worker = scripted([call(PROFILE), AIMessage(content="음, 좋은 공고네요!"), final("SILENT")])
    assert start(session, worker).decision == "silent"


def test_still_unreadable_answer_is_a_failure_not_a_guess(session, scripted):
    run = start(session, scripted([call(PROFILE), AIMessage(content="글쎄요"), AIMessage(content="모르겠어요")]))
    assert run.decision is None and run.failures == 1


def test_truncated_model_answer_is_retried(session, scripted):
    cut = AIMessage(content="```json {", response_metadata={"stop_reason": "max_tokens"})
    worker = scripted([call(PROFILE), cut, final("SILENT")])
    run = start(session, worker)
    assert run.status == "queued" and run.failures == 1
    session.execute(text("UPDATE runs SET run_after = now()"))
    session.commit()
    drain(worker)
    session.refresh(run)
    assert run.status == "done"
    assert [s.ok for s in steps(session, run.id, "model")] == [True, False, True]


def test_budget_stops_before_calling_the_model(session, scripted, settings):
    run, _ = runs.enqueue(session, **event())
    run.engine = "claude-sonnet-5-6"
    session.add(RunStep(run_id=run.id, attempt=0, kind="model", detail={}, cost_usd=settings.daily_budget_usd))
    session.commit()
    drain(scripted([]))  # 모델을 부르면 StopIteration으로 실패한다
    session.refresh(run)
    assert run.status == "failed" and "비용" in run.error


def test_cost_counts_cache_reads_and_writes_separately():
    message = AIMessage(
        content="",
        usage_metadata={
            "input_tokens": 10_000,
            "output_tokens": 1_000,
            "total_tokens": 11_000,
            "input_token_details": {"cache_read": 6_000, "cache_creation": 0, "ephemeral_5m_input_tokens": 3_000},
        },
    )
    p_in, p_write, p_read, p_out = PRICES["claude-sonnet-5-6"]
    expected = (1_000 * p_in + 3_000 * p_write + 6_000 * p_read + 1_000 * p_out) / 1e6
    assert usage("claude-sonnet-5-6", message)["cost_usd"] == pytest.approx(expected)
    assert usage("처음 보는 모델", message)["cost_usd"] > expected


def test_same_event_makes_one_run(session):
    ids = set()

    def send():
        with SessionLocal() as s:
            ids.add(runs.enqueue(s, **event())[0].id)

    threads = [threading.Thread(target=send) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(ids) == 1 and isinstance(ids.pop(), uuid.UUID)
