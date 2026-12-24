"""러비 API. 판단은 하지 않는다. 이벤트와 사용자의 답을 받아 적고, 워커가 남긴 결과를 보여준다."""

import uuid

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import approvals, career, runs, seed, views
from app.config import Settings, get_settings
from app.db import get_session
from app.models import Approval, Document, PlanStep, Run
from app.schemas import (
    CatalogEvent,
    DecisionIn,
    DeclineIn,
    Desk,
    EventIn,
    Ops,
    Persona,
    Preview,
    PreviewIn,
    ProfileChanges,
    ProfileOut,
    ProfileSaved,
    RunDetail,
    RunSummary,
    StepIn,
)

app = FastAPI(title="Lovvy API", version="2.0.0")


@app.exception_handler(career.Missing)
def not_found(_: Request, __: career.Missing) -> JSONResponse:
    return JSONResponse({"detail": "찾을 수 없어요. 주소가 맞는지, 이 사용자의 것인지 확인해 주세요."}, 404)


@app.exception_handler(career.Invalid)
def bad_value(_: Request, error: career.Invalid) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 400)


@app.get("/api/health")
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    session.execute(text("select 1"))
    return {"status": "ok"}


@app.get("/api/users")
def list_users(session: Session = Depends(get_session)) -> list[Persona]:
    return views.personas(session)


@app.get("/api/users/{user_id}/desk")
def get_desk(user_id: str, session: Session = Depends(get_session)) -> Desk:
    return views.desk(session, user_id)


# ---- 실행 기록과 승인 ----


@app.get("/api/users/{user_id}/runs/{run_id}")
def get_run(user_id: str, run_id: uuid.UUID, session: Session = Depends(get_session)) -> RunDetail:
    return views.run_detail(session, views.owned_run(session, user_id, run_id))


@app.post("/api/users/{user_id}/runs/{run_id}/retry", status_code=202)
def retry_run(user_id: str, run_id: uuid.UUID, session: Session = Depends(get_session)) -> RunSummary:
    run = views.owned_run(session, user_id, run_id)
    if run.status != "failed":
        raise HTTPException(409, "실패한 실행만 다시 시도할 수 있어요.")
    run, _ = runs.enqueue(
        session,
        event_id=run.event_id,
        event_type=run.event_type,
        user_id=run.user_id,
        opportunity_id=run.opportunity_id,
        occurred_at=run.occurred_at,
        payload=run.payload,
    )
    return views.summary(session, run)


@app.post("/api/users/{user_id}/runs/{run_id}/decline")
def decline_run(
    user_id: str, run_id: uuid.UUID, body: DeclineIn, session: Session = Depends(get_session)
) -> RunSummary:
    """추천 자체를 거절한다. 같은 분야를 두 번 거절하면 다음부터 알리지 않는다."""
    run = views.owned_run(session, user_id, run_id)
    asked = select(Approval.id).where(Approval.run_id == run.id, Approval.status != "blocked").limit(1)
    if run.decision != "act" and session.scalar(asked) is None:
        raise HTTPException(409, "추천한 공고만 거절할 수 있어요.")
    career.record_outcome(session, run.event_id, user_id, run.opportunity_id, "declined", body.reason)
    session.commit()
    return views.summary(session, run)


@app.post("/api/users/{user_id}/approvals/{approval_id}/preview")
def preview_approval(
    user_id: str, approval_id: uuid.UUID, body: PreviewIn, session: Session = Depends(get_session)
) -> Preview:
    row = session.scalar(select(Approval).where(Approval.id == approval_id, Approval.user_id == user_id))
    if row is None:
        raise career.Missing(approval_id)
    return Preview(**approvals.preview(session, row.tool, user_id, row.opportunity_id, body.content))


@app.post("/api/users/{user_id}/approvals/{approval_id}/decision", status_code=202)
def decide_approval(
    user_id: str, approval_id: uuid.UUID, body: DecisionIn, session: Session = Depends(get_session)
) -> RunDetail:
    """답만 적고 바로 돌아간다. 저장은 워커가 멈췄던 실행을 이어서 한다."""
    try:
        row, fresh = approvals.decide(session, approval_id, user_id, body.action, body.content, body.reason)
    except approvals.AlreadyDecided:
        raise HTTPException(409, "이미 다르게 답한 요청이에요. 화면을 새로고침해 주세요.") from None
    run = session.get(Run, row.run_id)
    if fresh:
        edited = row.content != row.proposed
        action = "edit" if edited and body.action != "reject" else body.action
        runs.add_step(
            session,
            run,
            "answered",
            row.tool,
            ok=body.action != "reject",
            detail={"action": action, "reason": row.reason, "approval_id": str(row.id)},
        )
        runs.resume_if_answered(session, run.id)
    session.commit()
    return views.run_detail(session, run)


@app.get("/api/users/{user_id}/documents/{document_id}.md", response_class=PlainTextResponse)
def download_document(user_id: str, document_id: uuid.UUID, session: Session = Depends(get_session)) -> str:
    row = session.scalar(select(Document).where(Document.id == document_id, Document.user_id == user_id))
    if row is None:
        raise career.Missing(document_id)
    return row.content


# ---- 사용자가 직접 고치는 것 ----


@app.get("/api/users/{user_id}/profile")
def get_profile(user_id: str, session: Session = Depends(get_session)) -> ProfileOut:
    return views.profile(session, user_id)


@app.post("/api/users/{user_id}/profile")
def save_profile(user_id: str, body: ProfileChanges, session: Session = Depends(get_session)) -> ProfileSaved:
    changes = body.model_dump(exclude_unset=True)
    if (year := (changes.get("facts") or {}).get("year")) is not None and year not in (1, 2, 3, 4, 5, 6):
        raise career.Invalid("학년은 1부터 6 사이의 숫자로 적어 주세요")
    career.update_profile(session, user_id, changes)
    session.commit()

    latest = select(Run).where(Run.user_id == user_id).order_by(Run.occurred_at.desc(), Run.seq.desc())
    seen: dict[str, Run] = {}
    for run in session.scalars(latest):
        seen.setdefault(run.opportunity_id, run)
    held = next((r for r in seen.values() if r.decision == "hold"), None)
    recheck = None
    if held:
        recheck, _ = runs.enqueue(
            session,
            event_id=f"L-{uuid.uuid4().hex[:8]}",
            event_type="USER_PROFILE_UPDATED",
            user_id=user_id,
            opportunity_id=held.opportunity_id,
            occurred_at=views.demo_now(session, user_id),
            payload={},
        )
    return ProfileSaved(
        profile=views.profile(session, user_id), rechecking=views.summary(session, recheck) if recheck else None
    )


@app.post("/api/users/{user_id}/steps/{step_id}")
def check_step(user_id: str, step_id: int, body: StepIn, session: Session = Depends(get_session)) -> Desk:
    career.set_step_done(session, user_id, step_id, body.done)
    session.commit()
    return views.desk(session, user_id)


@app.post("/api/users/{user_id}/plans/{opportunity_id}/reschedule", status_code=202)
def ask_reschedule(user_id: str, opportunity_id: str, session: Session = Depends(get_session)) -> RunSummary:
    """밀린 일정의 조정안을 러비에게 부탁한다. 답을 기다리는 조정안이 있으면 새로 만들지 않는다."""
    if session.scalar(select(PlanStep.id).filter_by(user_id=user_id, opportunity_id=opportunity_id).limit(1)) is None:
        raise career.Missing(opportunity_id)
    open_run = session.scalar(
        select(Run).where(
            Run.user_id == user_id,
            Run.opportunity_id == opportunity_id,
            Run.event_type == "PLAN_OVERDUE",
            Run.status.in_(("queued", "running", "waiting_approval")),
        )
    )
    if open_run is None:
        open_run, _ = runs.enqueue(
            session,
            event_id=f"L-{uuid.uuid4().hex[:8]}",
            event_type="PLAN_OVERDUE",
            user_id=user_id,
            opportunity_id=opportunity_id,
            occurred_at=views.demo_now(session, user_id),
        )
    return views.summary(session, open_run)


# ---- 이벤트와 운영 ----


@app.get("/api/events")
def list_events(session: Session = Depends(get_session)) -> list[CatalogEvent]:
    return views.events(session)


@app.post("/api/events", status_code=202)
def receive_event(body: EventIn, session: Session = Depends(get_session)) -> RunSummary:
    """저장소에 있는 이벤트만 받는다. 같은 이벤트를 다시 보내면 처음 만든 실행을 돌려준다."""
    event = next((e for e in seed.catalog() if e["event_id"] == body.event_id), None)
    if event is None:
        raise HTTPException(404, "없는 이벤트예요.")
    run, _ = seed.receive(session, event)
    return views.summary(session, run)


@app.get("/api/ops")
def get_ops(session: Session = Depends(get_session), settings: Settings = Depends(get_settings)) -> Ops:
    return views.ops(session, settings)


@app.post("/api/demo/reset", status_code=204)
def reset_demo(session: Session = Depends(get_session), settings: Settings = Depends(get_settings)) -> None:
    if not settings.demo_mode:
        raise HTTPException(403, "데모가 아닌 서버에서는 되돌릴 수 없어요.")
    seed.wipe(session)
    seed.seed(session)
