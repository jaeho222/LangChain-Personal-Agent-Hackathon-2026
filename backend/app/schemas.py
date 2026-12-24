import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Decision = Literal["act", "silent", "hold"]
RunStatus = Literal["queued", "running", "waiting_approval", "done", "failed"]
Tool = Literal[
    "create_application_plan", "save_application_draft", "add_application", "update_career_plan", "reschedule_plan"
]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Posting(BaseModel):
    opportunity_id: str
    organization: str
    title: str
    kind: str
    goal: str
    deadline: str | None
    source_url: str
    required_skills: list[str]
    preferred_skills: list[str]
    documents: list[str] = []
    source_note: str


class Check(BaseModel):
    key: Literal["goal", "eligibility", "schedule", "skills"]
    label: str
    status: Literal["yes", "no", "unknown"]
    note: str


class RunSummary(BaseModel):
    id: uuid.UUID
    event_id: str
    event_type: str
    occurred_at: datetime
    status: RunStatus
    engine: str | None
    decision: Decision | None
    reason: str
    question: str
    error: str | None
    checks: list[Check]
    declined: bool
    posting: Posting
    cost_usd: float
    working_ms: int


class PreviewRow(BaseModel):
    kind: Literal["add", "remove", "move", "replace", "keep"]
    label: str
    before: str | None
    after: str | None


class Preview(BaseModel):
    summary: str
    rows: list[PreviewRow]
    warnings: list[str]
    error: str | None


class ApprovalOut(BaseModel):
    id: uuid.UUID
    tool: Tool
    status: Literal["pending", "approved", "rejected", "blocked", "done"]
    proposed: str | None
    content: str | None
    reason: str
    created_at: datetime
    decided_at: datetime | None
    document_id: str | None
    preview: Preview | None


class StepOut(Out):
    id: int
    attempt: int
    kind: str
    name: str
    ok: bool
    detail: dict[str, Any]
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int | None
    created_at: datetime


class Evidence(BaseModel):
    tool: str
    finding: str


class RunDetail(RunSummary):
    note: str
    user_message: str
    evidence: list[Evidence]
    outputs: list[str]
    issues: list[str]
    approvals: list[ApprovalOut]
    steps: list[StepOut]
    created_at: datetime
    finished_at: datetime | None


class PlanStepOut(BaseModel):
    id: int
    date: date
    text: str
    done: bool
    fixed: bool
    overdue: bool


class PlanOut(BaseModel):
    posting: Posting
    steps: list[PlanStepOut]


class DocumentOut(Out):
    id: uuid.UUID
    kind: Literal["draft", "checklist"]
    opportunity_id: str
    title: str
    content: str
    created_at: datetime


class Persona(BaseModel):
    id: str
    name: str
    fictional: bool
    waiting: int


class Desk(BaseModel):
    """한 사용자의 화면에 필요한 것 전부. now는 데모 시계(마지막으로 받은 이벤트의 시각)다."""

    now: datetime
    runs: list[RunSummary]
    plans: list[PlanOut]
    watchlist: list[Posting]
    applications: list[Posting]
    documents: list[DocumentOut]


class ProfileOut(BaseModel):
    user_id: str
    name: str
    goals: list[str]
    skills: list[str]
    certificates: list[str]
    projects: list[str]
    unavailable: list[dict[str, str]] | None
    facts: dict[str, Any]
    career_plan: str | None
    suggestions: dict[str, list[str]]


class ProfileChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goals: list[str] | None = Field(None, max_length=5)
    skills: list[str] | None = Field(None, max_length=10)
    certificates: list[str] | None = Field(None, max_length=10)
    unavailable: list[dict[str, str]] | None = None
    facts: dict[Literal["year", "graduation_date"], Any] | None = None


class ProfileSaved(BaseModel):
    profile: ProfileOut
    # 확인을 기다리던 공고가 있으면 바뀐 프로필로 다시 살펴본다.
    rechecking: RunSummary | None


class PreviewIn(BaseModel):
    content: str = Field(max_length=20_000)


class DecisionIn(BaseModel):
    action: Literal["approve", "edit", "reject"]
    content: str | None = Field(None, max_length=20_000)
    reason: str = Field("", max_length=200)


class DeclineIn(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


class StepIn(BaseModel):
    done: bool


class EventIn(BaseModel):
    event_id: str


class CatalogEvent(BaseModel):
    event_id: str
    type: str
    user_id: str
    user_name: str
    occurred_at: datetime
    note: str
    posting: Posting
    status: RunStatus | None
    decision: Decision | None
    run_id: uuid.UUID | None


class ToolStat(BaseModel):
    kind: str
    name: str
    calls: int
    failed: int
    p50_ms: int
    p95_ms: int
    cost_usd: float


class Ops(BaseModel):
    worker_alive: bool
    engine: str | None
    demo_mode: bool
    daily_budget_usd: float
    spent_today_usd: float
    runs: dict[str, int]
    decisions: dict[str, int]
    approvals: dict[str, int]
    tools: list[ToolStat]
