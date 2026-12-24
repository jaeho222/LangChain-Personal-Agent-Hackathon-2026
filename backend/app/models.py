import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Identity, Index, Numeric, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EVENT_TYPES = (
    "NEW_OPPORTUNITY",
    "DUPLICATE_EVENT",
    "USER_PROFILE_UPDATED",
    "SKILL_GAP_DETECTED",
    "DEADLINE_APPROACHING",
    "APPLICATION_RESULT",
    "PLAN_OVERDUE",
)
WRITE_TOOLS = (
    "create_application_plan",
    "save_application_draft",
    "add_application",
    "update_career_plan",
    "reschedule_plan",
)
RUN_STATUSES = ("queued", "running", "waiting_approval", "done", "failed")
APPROVAL_STATUSES = ("pending", "approved", "rejected", "blocked", "done")
DECISIONS = ("act", "silent", "hold")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    type_annotation_map = {datetime: TIMESTAMP(timezone=True), str: Text, dict: JSONB, list: JSONB}


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    goals: Mapped[list]
    skills: Mapped[list]
    certificates: Mapped[list]
    projects: Mapped[list]
    # None은 "일정을 아직 안 적음"이다. 빈 목록(불가 기간 없음)과 뜻이 다르다.
    unavailable: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    watchlist: Mapped[list]
    facts: Mapped[dict]
    fictional: Mapped[bool] = mapped_column(default=False)
    career_plan: Mapped[str | None]
    career_plan_approval_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approvals.id", use_alter=True, name="users_career_plan_approval_fk")
    )

    __table_args__ = (
        CheckConstraint(
            "career_plan IS NULL OR career_plan_approval_id IS NOT NULL", name="users_career_plan_approved_check"
        ),
    )


class Opportunity(Base):
    """공고는 기관마다 항목이 달라 받은 모양 그대로 둔다."""

    __tablename__ = "opportunities"

    id: Mapped[str] = mapped_column(primary_key=True)
    body: Mapped[dict]


class Run(Base):
    """이벤트 한 건 = 실행 한 건. 작업 큐이자 판단 결과다. id는 LangGraph의 thread_id로도 쓴다."""

    __tablename__ = "runs"
    __table_args__ = (
        # 같은 이벤트가 몇 번을 도착해도 실행은 하나만 생긴다.
        UniqueConstraint("user_id", "event_id"),
        CheckConstraint(_in("event_type", EVENT_TYPES), name="runs_event_type_check"),
        CheckConstraint(_in("status", RUN_STATUSES), name="runs_status_check"),
        CheckConstraint(_in("decision", DECISIONS), name="runs_decision_check"),
        Index("ix_runs_queue", "user_id", "seq", postgresql_where=text("status IN ('queued', 'running')")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    seq: Mapped[int] = mapped_column(Identity(), unique=True)
    event_id: Mapped[str]
    event_type: Mapped[str]
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    opportunity_id: Mapped[str] = mapped_column(ForeignKey("opportunities.id"))
    occurred_at: Mapped[datetime]
    payload: Mapped[dict]

    # 'claude-…'이면 모델, 'rules'면 규칙 판단기. 워커가 처음 집을 때 정하고 이어서 실행할 때도 바꾸지 않는다.
    engine: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="queued")
    # 집을 때마다 1씩 늘고 줄지 않는다. 늦게 살아난 옛 워커를 걸러내는 번호로 쓴다.
    attempts: Mapped[int] = mapped_column(default=0)
    failures: Mapped[int] = mapped_column(default=0)
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    lease_until: Mapped[datetime | None]
    profile_applied: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None]

    # 네 가지 조건(목표·자격·일정·역량)을 코드로 대조한 결과. 화면의 네잎이다.
    checks: Mapped[list | None]
    note: Mapped[str] = mapped_column(default="")
    decision: Mapped[str | None]
    # 모델이 낸 판단. 코드가 뒤집었으면 decision과 다르다.
    model_decision: Mapped[str | None]
    reason: Mapped[str] = mapped_column(default="")
    user_message: Mapped[str] = mapped_column(default="")
    question: Mapped[str] = mapped_column(default="")
    evidence: Mapped[list] = mapped_column(default=list)
    outputs: Mapped[list] = mapped_column(default=list)
    issues: Mapped[list] = mapped_column(default=list)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class Approval(Base):
    """쓰기 도구 호출 한 번 = 승인 한 건. 이 줄이 approved가 아니면 어떤 쓰기도 실행되지 않는다."""

    __tablename__ = "approvals"
    __table_args__ = (
        UniqueConstraint("run_id", "tool_call_id"),
        CheckConstraint(_in("tool", WRITE_TOOLS), name="approvals_tool_check"),
        CheckConstraint(_in("status", APPROVAL_STATUSES), name="approvals_status_check"),
        Index("ix_approvals_pending", "user_id", postgresql_where=text("status = 'pending'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    tool_call_id: Mapped[str]
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    opportunity_id: Mapped[str] = mapped_column(ForeignKey("opportunities.id"))
    tool: Mapped[str]
    # 러비가 처음 제안한 내용과, 사용자가 승인한 내용. 고쳐서 승인하면 달라진다.
    proposed: Mapped[str | None]
    content: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="pending")
    reason: Mapped[str] = mapped_column(default="")
    result: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    decided_at: Mapped[datetime | None]
    executed_at: Mapped[datetime | None]


class RunStep(Base):
    """실행 기록. 받은 일, 모델 호출, 도구 호출, 승인, 차단을 시간순으로 남긴다. 비용 상한도 이 표를 읽는다."""

    __tablename__ = "run_steps"
    __table_args__ = (Index("ix_run_steps_run", "run_id", "id"), Index("ix_run_steps_created", "created_at"))

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    attempt: Mapped[int]
    kind: Mapped[str]
    name: Mapped[str] = mapped_column(default="")
    ok: Mapped[bool] = mapped_column(default=True)
    detail: Mapped[dict]
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6), default=0)
    latency_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Outcome(Base):
    """판단(judgement)과 사용자의 대답(reply). 다음 판단이 이 이력을 읽는다."""

    __tablename__ = "outcomes"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'judgement' AND decision IN ('act', 'silent', 'hold')) OR "
            "(kind = 'reply' AND decision = 'declined')",
            name="outcomes_decision_check",
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), unique=True)
    event_id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    opportunity_id: Mapped[str] = mapped_column(ForeignKey("opportunities.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(primary_key=True)
    decision: Mapped[str]
    reason: Mapped[str | None]


# 아래 표에는 승인 번호가 반드시 붙는다. 승인 없이 저장하려는 코드는 DB가 거부한다.


class Application(Base):
    __tablename__ = "applications"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    opportunity_id: Mapped[str] = mapped_column(ForeignKey("opportunities.id"), primary_key=True)
    approval_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("approvals.id"))


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    approval_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("approvals.id"), unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    opportunity_id: Mapped[str] = mapped_column(ForeignKey("opportunities.id"))
    kind: Mapped[str]
    content: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PlanStep(Base):
    __tablename__ = "plan_steps"
    __table_args__ = (Index("ix_plan_steps_owner", "user_id", "opportunity_id", "step_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    approval_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("approvals.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    opportunity_id: Mapped[str] = mapped_column(ForeignKey("opportunities.id"))
    step_date: Mapped[date]
    text: Mapped[str]
    done: Mapped[bool] = mapped_column(default=False)
    # 마지막 제출일. 옮길 수 없다.
    fixed: Mapped[bool] = mapped_column(default=False)


class WorkerStatus(Base):
    """워커가 살아 있는지, 무엇으로 판단하는지. API에는 모델 키가 없어 워커가 직접 남긴다."""

    __tablename__ = "worker_status"

    name: Mapped[str] = mapped_column(primary_key=True)
    engine: Mapped[str]
    seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
