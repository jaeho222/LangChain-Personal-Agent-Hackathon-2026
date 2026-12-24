"""화면에 내보낼 모양으로 읽는다. 쓰기는 없다."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import approvals, career, runs
from app.config import Settings
from app.models import Application, Approval, Document, Opportunity, Outcome, PlanStep, Run, RunStep, User, WorkerStatus
from app.schemas import (
    ApprovalOut,
    CatalogEvent,
    Desk,
    DocumentOut,
    Ops,
    Persona,
    PlanOut,
    PlanStepOut,
    Posting,
    Preview,
    ProfileOut,
    RunDetail,
    RunSummary,
    StepOut,
    ToolStat,
)
from app.seed import catalog

COMMON_CERTIFICATES = [
    "SQLD",
    "ADsP",
    "정보처리기사",
    "컴퓨터활용능력 1급",
    "TOEIC",
    "OPIc",
    "ISTQB",
    "빅데이터분석기사",
]


def _postings(session: Session, ids: set[str] | None = None) -> dict[str, Posting]:
    query = select(Opportunity)
    if ids is not None:
        query = query.where(Opportunity.id.in_(ids))
    return {o.id: Posting.model_validate(o.body) for o in session.scalars(query)}


def _summaries(session: Session, rows: list[Run]) -> list[RunSummary]:
    postings = _postings(session, {r.opportunity_id for r in rows})
    totals = {
        run_id: (float(cost), int(ms or 0))
        for run_id, cost, ms in session.execute(
            select(RunStep.run_id, func.sum(RunStep.cost_usd), func.sum(RunStep.latency_ms))
            .where(RunStep.run_id.in_([r.id for r in rows]))
            .group_by(RunStep.run_id)
        )
    }
    declined = {
        tuple(row)
        for row in session.execute(
            select(Outcome.user_id, Outcome.event_id).where(
                Outcome.kind == "reply", Outcome.event_id.in_([r.event_id for r in rows])
            )
        )
    }
    fields = ("id", "event_id", "event_type", "occurred_at", "status", "engine", "decision", "reason", "question")
    return [
        RunSummary(
            **{f: getattr(r, f) for f in fields},
            error=r.error,
            checks=r.checks or [],
            declined=(r.user_id, r.event_id) in declined,
            posting=postings[r.opportunity_id],
            cost_usd=totals.get(r.id, (0, 0))[0],
            working_ms=totals.get(r.id, (0, 0))[1],
        )
        for r in rows
    ]


def summary(session: Session, run: Run) -> RunSummary:
    return _summaries(session, [run])[0]


def personas(session: Session) -> list[Persona]:
    waiting = dict(
        session.execute(
            select(Approval.user_id, func.count()).where(Approval.status == "pending").group_by(Approval.user_id)
        ).all()
    )
    users = session.scalars(select(User).order_by(User.id))
    return [Persona(id=u.id, name=u.name, fictional=u.fictional, waiting=waiting.get(u.id, 0)) for u in users]


def demo_now(session: Session, user_id: str) -> datetime:
    """데모 공고는 지난 날짜라, 마지막으로 받은 이벤트의 시각을 '지금'으로 삼는다."""
    latest = session.scalar(select(func.max(Run.occurred_at)).where(Run.user_id == user_id))
    return latest or session.scalar(select(func.now()))


def desk(session: Session, user_id: str) -> Desk:
    user = career.user(session, user_id)
    now = demo_now(session, user_id)
    today = now.astimezone(career.KST).date()
    rows = list(session.scalars(select(Run).where(Run.user_id == user_id).order_by(Run.occurred_at.desc())))
    steps = session.scalars(
        select(PlanStep).where(PlanStep.user_id == user_id).order_by(PlanStep.step_date, PlanStep.id)
    )
    plans: dict[str, list[PlanStepOut]] = {}
    for s in steps:
        plans.setdefault(s.opportunity_id, []).append(
            PlanStepOut(
                id=s.id,
                date=s.step_date,
                text=s.text,
                done=s.done,
                fixed=s.fixed,
                overdue=not s.done and s.step_date < today,
            )
        )
    applied = list(session.scalars(select(Application.opportunity_id).where(Application.user_id == user_id)))
    documents = list(
        session.scalars(select(Document).where(Document.user_id == user_id).order_by(Document.created_at.desc()))
    )
    postings = _postings(session, {*plans, *applied, *user.watchlist, *(d.opportunity_id for d in documents)})
    return Desk(
        now=now,
        runs=_summaries(session, rows),
        plans=[PlanOut(posting=postings[o], steps=s) for o, s in plans.items()],
        watchlist=[postings[o] for o in user.watchlist],
        applications=[postings[o] for o in applied],
        documents=[_document(d, postings[d.opportunity_id]) for d in documents],
    )


def _document(d: Document, posting: Posting) -> DocumentOut:
    fields = ("id", "kind", "opportunity_id", "content", "created_at")
    return DocumentOut(**{f: getattr(d, f) for f in fields}, title=f"{posting.organization} {posting.title}")


def owned_run(session: Session, user_id: str, run_id: uuid.UUID) -> Run:
    run = session.scalar(select(Run).where(Run.id == run_id, Run.user_id == user_id))
    if run is None:
        raise career.Missing(run_id)
    return run


def run_detail(session: Session, run: Run) -> RunDetail:
    asked = session.scalars(select(Approval).where(Approval.run_id == run.id).order_by(Approval.created_at))
    steps = session.scalars(select(RunStep).where(RunStep.run_id == run.id).order_by(RunStep.id))
    out = []
    for a in asked:
        # 이미 끝난 승인은 '지금과의 차이'를 다시 계산하면 틀린 말이 된다. 답을 기다리는 것만 보여준다.
        diff = None
        if a.status == "pending":
            diff = Preview(**approvals.preview(session, a.tool, a.user_id, a.opportunity_id, a.content))
        fields = ("id", "tool", "status", "proposed", "content", "reason", "created_at", "decided_at")
        document_id = (a.result or {}).get("document_id")
        out.append(ApprovalOut(**{f: getattr(a, f) for f in fields}, document_id=document_id, preview=diff))
    fields = ("note", "user_message", "evidence", "outputs", "issues", "created_at", "finished_at")
    return RunDetail(
        **summary(session, run).model_dump(),
        **{f: getattr(run, f) for f in fields},
        approvals=out,
        steps=[StepOut.model_validate(s) for s in steps],
    )


def profile(session: Session, user_id: str) -> ProfileOut:
    """추천은 희망 분야의 공고가 많이 요구하는 순서로 낸다."""
    data = career.profile(session, user_id)
    bodies = list(session.scalars(select(Opportunity.body)))
    counts: dict[str, int] = {}
    for body in bodies:
        if body["goal"] in data["goals"]:
            for skill in body["required_skills"] + body["preferred_skills"]:
                counts[skill] = counts.get(skill, 0) + 1
    ranked = sorted(counts, key=lambda s: (-counts[s], s))
    suggestions = {
        "goals": sorted({b["goal"] for b in bodies}),
        "skills": ranked,
        "certificates": COMMON_CERTIFICATES,
    }
    data["suggestions"] = {k: [x for x in v if x not in data[k]][:8] for k, v in suggestions.items()}
    data.pop("watchlist")
    return ProfileOut(**data)


def events(session: Session) -> list[CatalogEvent]:
    received = {(r.user_id, r.event_id): r for r in session.scalars(select(Run))}
    names = dict(session.execute(select(User.id, User.name)).all())
    postings = _postings(session)
    out = []
    for e in catalog():
        run = received.get((e["user_id"], e["event_id"]))
        out.append(
            CatalogEvent(
                **{k: e[k] for k in ("event_id", "type", "user_id", "occurred_at")},
                user_name=names[e["user_id"]],
                note=e.get("note", ""),
                posting=postings[e["opportunity_id"]],
                status=run.status if run else None,
                decision=run.decision if run else None,
                run_id=run.id if run else None,
            )
        )
    return out


def ops(session: Session, settings: Settings) -> Ops:
    worker = session.get(WorkerStatus, "worker")
    alive = select(func.count()).where(WorkerStatus.seen_at > func.now() - timedelta(seconds=settings.lease_seconds))
    p50 = func.percentile_cont(0.5).within_group(RunStep.latency_ms)
    p95 = func.percentile_cont(0.95).within_group(RunStep.latency_ms)
    stats = session.execute(
        select(
            RunStep.kind,
            RunStep.name,
            func.count(),
            func.count().filter(~RunStep.ok),
            p50,
            p95,
            func.sum(RunStep.cost_usd),
        )
        .where(RunStep.kind.in_(("model", "tool", "blocked")), RunStep.latency_ms.is_not(None))
        .group_by(RunStep.kind, RunStep.name)
        .order_by(RunStep.kind, func.count().desc())
    )

    def count(column) -> dict[str, int]:
        rows = select(column, func.count()).where(column.is_not(None)).group_by(column)
        return dict(session.execute(rows).all())

    return Ops(
        worker_alive=bool(session.scalar(alive)),
        engine=worker.engine if worker else None,
        demo_mode=settings.demo_mode,
        daily_budget_usd=settings.daily_budget_usd,
        spent_today_usd=runs.spent_today(session),
        runs=count(Run.status),
        decisions=count(Run.decision),
        approvals=count(Approval.status),
        tools=[
            ToolStat(kind=k, name=n, calls=c, failed=f, p50_ms=round(a), p95_ms=round(b), cost_usd=float(cost))
            for k, n, c, f, a, b, cost in stats
        ],
    )
