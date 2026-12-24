"""PostgreSQL을 실행 큐로 쓴다. 승인 대기도 상태 하나일 뿐이라, 서버가 꺼졌다 켜져도 그대로 남는다.

queued → running → waiting_approval → queued → running → done
- 같은 이벤트는 (user_id, event_id)로 한 번만 받는다.
- 한 사용자의 실행은 도착한 순서대로 하나씩 처리한다. 앞의 판단이 뒤의 판단에 영향을 주기 때문이다.
- 워커가 죽으면 lease가 끝난 뒤 다른 워커가 체크포인트에서 이어받는다.
- attempts는 줄지 않는 번호다. 늦게 살아난 옛 워커는 번호가 달라 결과를 쓸 수 없다.
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from app import career
from app.models import EVENT_TYPES, Approval, Run, RunStep

CLAIM_LOCK = 7_301_001


class LostLease(Exception):
    """실행의 소유권이 다른 워커로 넘어갔다."""


def add_step(session: Session, run: Run, kind: str, name: str = "", *, ok: bool = True, **fields) -> None:
    detail = fields.pop("detail", {})
    session.add(RunStep(run_id=run.id, attempt=run.attempts, kind=kind, name=name, ok=ok, detail=detail, **fields))


def enqueue(
    session: Session,
    *,
    event_id: str,
    event_type: str,
    user_id: str,
    opportunity_id: str,
    occurred_at: str | datetime,
    payload: dict | None = None,
    engine: str | None = None,
) -> tuple[Run, bool]:
    """(실행, 새로 만들었는지). 실패로 끝난 실행은 같은 이벤트를 다시 보내면 이어서 시도한다."""
    if not event_id:
        raise career.Invalid("이벤트 번호가 없어요")
    if event_type not in EVENT_TYPES:
        raise career.Invalid(f"알 수 없는 이벤트 종류예요: {event_type}")
    career.user(session, user_id)
    career.opportunity(session, opportunity_id)
    created = session.scalar(
        insert(Run)
        .values(
            id=uuid.uuid4(),
            event_id=event_id,
            event_type=event_type,
            user_id=user_id,
            opportunity_id=opportunity_id,
            occurred_at=career.parse_time(occurred_at),
            payload=payload or {},
            engine=engine,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "event_id"])
        .returning(Run.id)
    )
    run = session.scalars(select(Run).where(Run.user_id == user_id, Run.event_id == event_id).with_for_update()).one()
    if created:
        add_step(session, run, "received", event_type, detail={"event_id": event_id, "payload": payload or {}})
    elif run.status == "failed":
        run.status, run.failures, run.error, run.finished_at, run.run_after = "queued", 0, None, None, func.now()
        add_step(session, run, "received", event_type, detail={"event_id": event_id, "retry": True})
    session.commit()
    return run, created is not None


def claim_next(session: Session, *, lease_seconds: int, max_failures: int) -> Run | None:
    # 집는 순간만 한 줄로 세운다. 몇 ms짜리 일이라 워커가 여럿이어도 병목이 되지 않는다.
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": CLAIM_LOCK})
    expired = and_(Run.status == "running", Run.lease_until < func.now())
    session.execute(
        update(Run)
        .where(expired, Run.failures + 1 >= max_failures)
        .values(
            status="failed",
            failures=Run.failures + 1,
            error="처리하다가 여러 번 멈췄어요. 다시 시도를 눌러 주세요.",
            finished_at=func.now(),
            lease_until=None,
        )
    )
    other = aliased(Run)
    busy_or_earlier = exists().where(
        other.user_id == Run.user_id,
        other.id != Run.id,
        or_(other.status == "running", and_(other.status == "queued", other.seq < Run.seq)),
    )
    run = session.scalar(
        select(Run)
        # 멈춘 실행은 순서를 따지지 않고 먼저 이어받는다. 순서를 따지면 앞선 대기 실행과 서로 막는다.
        .where(or_(expired, and_(Run.status == "queued", Run.run_after <= func.now(), ~busy_or_earlier)))
        .order_by(Run.seq)
        .limit(1)
    )
    if run:
        if run.status == "running":
            run.failures += 1
        run.status = "running"
        run.attempts += 1
        run.lease_until = func.now() + timedelta(seconds=lease_seconds)
    session.commit()
    if run:
        session.refresh(run)
    return run


def lock_owned(session: Session, run_id: uuid.UUID, attempt: int) -> Run:
    """결과를 쓰기 직전에 소유권을 잠그고 확인한다. 커밋은 호출한 쪽이 한다."""
    run = session.scalar(
        select(Run).where(Run.id == run_id, Run.status == "running", Run.attempts == attempt).with_for_update()
    )
    if run is None:
        raise LostLease
    return run


def heartbeat(session: Session, run_id: uuid.UUID, attempt: int, lease_seconds: int) -> None:
    run = lock_owned(session, run_id, attempt)
    run.lease_until = func.now() + timedelta(seconds=lease_seconds)
    session.commit()


def resume_if_answered(session: Session, run_id: uuid.UUID) -> bool:
    """기다리던 승인이 모두 끝났으면 실행을 다시 큐에 넣는다."""
    run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
    waiting = session.scalar(select(func.count()).where(Approval.run_id == run_id, Approval.status == "pending"))
    if run is None or run.status != "waiting_approval" or waiting:
        return False
    run.status, run.failures, run.run_after = "queued", 0, func.now()
    session.flush()
    return True


def fail(session: Session, run_id: uuid.UUID, attempt: int, message: str, *, retry: bool, max_failures: int) -> None:
    run = lock_owned(session, run_id, attempt)
    run.failures += 1
    run.lease_until = None
    again = retry and run.failures < max_failures
    add_step(session, run, "error", ok=False, detail={"message": message, "retry": again})
    if again:
        run.status, run.run_after = "queued", func.now() + timedelta(seconds=5 * 2**run.failures)
    else:
        run.status, run.error, run.finished_at = "failed", message, func.now()
    session.commit()


def spent_today(session: Session) -> float:
    return float(
        session.scalar(
            select(func.coalesce(func.sum(RunStep.cost_usd), 0)).where(
                RunStep.created_at >= func.date_trunc("day", func.now())
            )
        )
    )
