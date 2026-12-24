"""모델의 최종 답을 읽고 검증한다. 근거가 없는 판단은 사용자에게 알리지 않는다."""

import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.models import Run

OUTPUT_KINDS = {"draft", "clarification", "skill_advice", "learning_plan", "checklist", "strategy"}
# 쓰기 도구가 실제로 성공했을 때만 인정하는 산출물
OUTPUT_NEEDS_WRITE = {
    "draft": "save_application_draft",
    "checklist": "create_application_plan",
    "learning_plan": "update_career_plan",
}
# 자격과 일정이 맞아야만 권할 수 있는 이벤트
NEEDS_FIT = {"NEW_OPPORTUNITY", "DUPLICATE_EVENT", "USER_PROFILE_UPDATED", "DEADLINE_APPROACHING"}


class Evidence(BaseModel):
    tool: str
    finding: str


class Decision(BaseModel):
    decision: Literal["act", "silent", "hold"]
    reason: str = Field(min_length=1)
    evidence: list[Evidence] = []
    user_message: str = ""
    question_to_user: str = ""
    outputs: list[str] = []

    @field_validator("decision", mode="before")
    @classmethod
    def lower(cls, value):
        return value.lower() if isinstance(value, str) else value

    @field_validator("reason", "user_message", "question_to_user")
    @classmethod
    def strip(cls, value: str) -> str:
        return value.strip()


def parse(text: str) -> Decision | None:
    """마지막 ```json 블록. 없거나 형식이 틀리면 None."""
    blocks = re.findall(r"```json\s*(\{.*?\})\s*```", text or "", flags=re.S)
    if not blocks:
        return None
    try:
        return Decision.model_validate(json.loads(blocks[-1]))
    except (json.JSONDecodeError, ValidationError):
        return None


def apply(run: Run, given: Decision, called: list[str]) -> None:
    """검증을 거친 판단을 run에 적는다. 코드가 바꾼 것은 issues에 이유를 남긴다."""
    issues: list[str] = []
    decision = given.decision
    evidence = [e.model_dump() for e in given.evidence if e.tool in called]
    if dropped := len(given.evidence) - len(evidence):
        issues.append(f"부르지 않은 도구를 근거로 든 항목 {dropped}개를 뺐어요")

    failed = [c for c in run.checks or [] if c["key"] in {"eligibility", "schedule"} and c["status"] == "no"]
    if decision == "act" and run.event_type in NEEDS_FIT and failed:
        decision = "silent"
        issues.append(f"코드로 대조한 결과와 달라 알리지 않았어요: {failed[0]['note']}")
    elif decision == "act" and not evidence:
        decision = "hold"
        issues.append("판단 근거를 확인하지 못해 추천하지 않았어요")

    question = given.question_to_user if decision == "hold" else ""
    if decision == "hold" and not question:
        unknown = next((c["note"] for c in run.checks or [] if c["status"] == "unknown"), None)
        question = f"{unknown}. 확인해 주실 수 있을까요?" if unknown else "공고를 직접 확인해 주시겠어요?"

    run.model_decision, run.decision = given.decision, decision
    run.reason = given.reason
    run.user_message = "" if decision == "silent" else given.user_message
    run.question = question
    run.evidence, run.issues = evidence, issues
    run.outputs = [
        kind
        for kind in dict.fromkeys(given.outputs)
        if decision != "silent"
        and kind in OUTPUT_KINDS
        and (kind not in OUTPUT_NEEDS_WRITE or OUTPUT_NEEDS_WRITE[kind] in called)
    ]
