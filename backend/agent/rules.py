"""규칙 판단기. API 키가 없을 때 Claude 자리에 들어간다.

모델과 똑같은 그래프, 도구, 승인, 기록을 지난다. 다른 점은 다음에 무엇을 할지를 규칙으로 정한다는 것뿐이다.
상태를 따로 갖지 않고 대화 기록만 보고 정하므로, 중간에 꺼졌다 켜져도 같은 답을 낸다.
자기소개서는 프로필에 적힌 사실을 옮긴 뼈대까지만 만든다. 문장을 지어내지 않는다.
"""

import json
import uuid
from datetime import date, timedelta

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

WRITES = {
    "save_application_draft",
    "create_application_plan",
    "update_career_plan",
    "reschedule_plan",
    "add_application",
}


class RuleModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "lovvy-rules"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=next_message(messages))])


def next_message(messages: list) -> AIMessage:
    event = _event(messages)
    results, answered = {}, None
    for m in messages:
        if isinstance(m, ToolMessage):
            if m.name in WRITES:
                answered = m
            elif m.status != "error":
                results[m.name] = json.loads(m.content)
    if "get_user_profile" not in results:
        return _read(event)
    return _judge(event, results, answered)


def _event(messages: list) -> dict:
    first = next(m for m in messages if isinstance(m, HumanMessage))
    return json.loads(first.content[first.content.index("{") :])


def _call(name: str, **args) -> dict:
    return {"name": name, "args": args, "id": f"rule_{uuid.uuid4().hex[:12]}", "type": "tool_call"}


def _read(event: dict) -> AIMessage:
    u, o, at = event["user_id"], event["opportunity_id"], event["occurred_at"]
    both = {"user_id": u, "opportunity_id": o}
    calls = [
        _call("get_user_profile", user_id=u),
        _call("get_opportunity", opportunity_id=o),
        _call("get_application_history", **both),
        _call("check_eligibility", **both, as_of=at),
        _call("check_schedule", **both),
        _call("analyze_skill_gap", **both),
    ]
    if event["type"] in {"DEADLINE_APPROACHING", "PLAN_OVERDUE"}:
        calls.append(_call("get_plan_progress", **both, as_of=at))
    return AIMessage(content="", tool_calls=calls)


def _final(decision: str, reason: str, evidence: list, *, message: str = "", question: str = "", outputs=()):
    body = {
        "decision": decision,
        "reason": reason,
        "evidence": [{"tool": t, "finding": f} for t, f in evidence],
        "user_message": message,
        "question_to_user": question,
        "outputs": list(outputs),
    }
    return AIMessage(content=f"```json\n{json.dumps(body, ensure_ascii=False)}\n```")


def _judge(event: dict, r: dict, answered: ToolMessage | None) -> AIMessage:
    me, op, past = r["get_user_profile"], r["get_opportunity"], r["get_application_history"]
    can, when, gap = r["check_eligibility"], r["check_schedule"], r["analyze_skill_gap"]
    name, kind, at = me["name"], event["type"], date.fromisoformat(event["occurred_at"][:10])
    both = {"user_id": event["user_id"], "opportunity_id": event["opportunity_id"]}

    def propose(tool: str, note: str, output: str | None, reason: str, evidence: list, content: str) -> AIMessage:
        if answered is None:
            return AIMessage(content=note, tool_calls=[_call(tool, **both, content=content)])
        if answered.status == "error":
            return _final("ACT", f"{reason} 다만 {name}님이 저장하지 않기로 해서 그대로 뒀어요.", evidence)
        return _final("ACT", reason, evidence, message=note, outputs=[output] if output else [])

    if kind == "DUPLICATE_EVENT":
        original = event["payload"].get("original_event_id")
        if any(x["event"] == original for x in past["decisions"] + past["reviews"]):
            found = ("get_application_history", f"{original}에서 이미 처리함")
            return _final("SILENT", "같은 공고를 이미 살펴봤어요. 다시 알리지 않았어요.", [found])

    if kind == "APPLICATION_RESULT":
        lacking = gap["required_missing"] + gap["preferred_missing"]
        result = event["payload"].get("result", "미상")
        focus = (
            f"{', '.join(lacking)} 경험을 먼저 채워 보세요."
            if lacking
            else "다음에는 프로젝트의 결과를 숫자로 적어 보세요."
        )
        return _final(
            "ACT",
            f"{op['title']} 결과가 {result}으로 등록됐어요.",
            [
                ("get_application_history", f"이 공고 기록 {len(past['reviews'])}건"),
                ("analyze_skill_gap", f"등록되지 않은 역량: {', '.join(lacking) or '없음'}"),
            ],
            message=f"{op['organization']} 지원 결과를 확인했어요. {focus} "
            f"비슷한 {op['goal']} 공고가 오면 이어서 살펴볼게요.",
            outputs=["strategy"],
        )

    if kind == "PLAN_OVERDUE":
        progress = r["get_plan_progress"]
        late = progress["overdue"]
        movable = [s for s in late if not s["fixed"]]
        submit = progress["submission_date"]
        if not movable or (submit and submit < at.isoformat()):
            seen = ("get_plan_progress", f"밀린 단계 {len(late)}개")
            return _final("SILENT", "지금 옮길 수 있는 밀린 일정이 없어요.", [seen])
        lines = []
        for i, step in enumerate(movable):
            new = min((at + timedelta(days=i)).isoformat(), submit or "9999-12-31")
            lines.append(f"{step['date']} {step['text']} -> {new}")
        return propose(
            "reschedule_plan",
            f"밀린 준비 일정 {len(movable)}개를 제출일 안에서 다시 놓아 봤어요. 제출일은 그대로예요.",
            None,
            f"{len(movable)}개 단계의 예정일이 지났고, 제출일 전에 끝낼 수 있어요.",
            [("get_plan_progress", f"밀린 단계 {len(movable)}개, 제출일 {submit}")],
            "\n".join(lines),
        )

    # 여기부터는 "이 공고가 맞는가"를 따진다. 하나라도 아니면 조용히 넘긴다.
    if can["status"] == "ineligible":
        return _final(
            "SILENT",
            f"지원 조건이 맞지 않아요: {', '.join(can['failed'])}",
            [("check_eligibility", str(can["failed"]))],
        )
    if when["status"] == "conflict":
        clash = when["reasons"][0]
        return _final(
            "SILENT",
            f"활동 기간이 {clash['reason']}({clash['start']} ~ {clash['end']})과 겹쳐요.",
            [("check_schedule", f"{clash['reason']} {clash['start']}~{clash['end']}")],
        )
    if gap["already_certified"]:
        return _final(
            "SILENT",
            f"{op['target_certificate']}를 이미 갖고 있어서 필요 없는 과정이에요.",
            [("analyze_skill_gap", f"{op['target_certificate']} 보유")],
        )
    if past["declined_goal_counts"].get(op["goal"], 0) >= 2:
        count = past["declined_goal_counts"][op["goal"]]
        return _final(
            "SILENT",
            f"{op['goal']} 분야를 {count}번 거절해서 알리지 않았어요.",
            [("get_application_history", f"{op['goal']} 거절 {count}회")],
        )
    if op["goal"] not in me["goals"]:
        return _final(
            "SILENT",
            f"{op['goal']} 분야는 {name}님이 고른 희망 분야가 아니에요.",
            [("get_user_profile", f"희망 분야: {', '.join(me['goals'])}")],
        )
    unsure = list(can["needs_confirmation"])
    if when["status"] == "unknown":
        unsure.append("참여할 수 있는 기간")
    if gap["required_missing"]:
        unsure.append(f"{', '.join(gap['required_missing'])} 경험")
    if unsure:
        return _final(
            "HOLD",
            "분야는 맞지만 확인되지 않은 조건이 있어서 판단을 미뤘어요.",
            [("check_eligibility", f"확인 필요: {', '.join(unsure)}")],
            question=f"{name}님, 이 조건을 확인해 주세요: {', '.join(unsure)}",
            outputs=["clarification"],
        )

    left = can["days_to_deadline"]
    fit = [
        ("check_eligibility", f"자격 충족, 마감까지 {left}일" if left is not None else "자격 충족"),
        ("check_schedule", "겹치는 일정 없음"),
        ("analyze_skill_gap", f"필수 역량 {len(gap['required_matched'])}개 충족"),
    ]
    lacking = gap["preferred_missing"]

    if kind == "USER_PROFILE_UPDATED":
        advice = (
            f"우대 조건인 {', '.join(lacking)} 경험을 채우면 더 좋아요." if lacking else "우대 조건도 모두 갖고 있어요."
        )
        return _final(
            "ACT",
            "바뀐 프로필로 다시 보니 지원 조건을 모두 채웠어요.",
            fit,
            message=f"{name}님, 이제 {op['title']}에 지원할 수 있어요. {advice}",
            outputs=["skill_advice"],
        )
    if kind == "SKILL_GAP_DETECTED":
        skill = event["payload"].get("skill") or (lacking[0] if lacking else op["goal"])
        return propose(
            "update_career_plan",
            f"{op['title']}에서 우대하는 {skill}를 준비하는 계획을 적어 봤어요. 기간은 편한 대로 고쳐 주세요.",
            "learning_plan",
            f"{skill} 경험이 아직 등록되지 않았고, 이 공고가 우대하는 역량이에요.",
            [("analyze_skill_gap", f"우대 역량 중 없음: {', '.join(lacking)}")],
            f"# {skill} 보완 계획\n\n1. 공식 입문 문서를 따라 예제 하나를 끝까지 실행하기\n"
            f"2. 지금 있는 프로젝트에 {skill}를 쓰는 부분 하나 만들기\n   - {me['projects'][0]}\n"
            "3. 한 일과 결과를 저장소에 정리하고 프로필의 보유 기술에 추가하기",
        )
    if kind == "DEADLINE_APPROACHING":
        if total := r["get_plan_progress"]["total"]:
            seen = ("get_plan_progress", f"저장된 단계 {total}개")
            return _final("SILENT", "이미 저장한 준비 일정이 있어서 새로 만들지 않았어요.", [seen])
        return propose(
            "create_application_plan",
            f"마감이 {left}일 남았어요. 공고가 요구한 서류를 날짜별로 나눠 봤어요.",
            "checklist",
            f"관심 공고의 마감이 {left}일 남았고 저장된 준비 일정이 없어요.",
            fit,
            _checklist(op, at, date.fromisoformat(op["deadline"][:10])),
        )
    return propose(
        "save_application_draft",
        f"{name}님의 희망 분야와 조건이 모두 맞는 공고예요. 프로필에 적힌 경험으로 자기소개서 뼈대를 만들었어요. "
        "빈칸은 직접 채워 주세요.",
        "draft",
        f"희망 분야인 {op['goal']} 공고이고, 자격과 일정이 모두 맞아요.",
        fit,
        _draft(me, op, gap),
    )


def _checklist(op: dict, today: date, last: date) -> str:
    tasks = [f"{d} 준비" for d in op.get("documents", [])] or ["지원 서류 준비"]
    room = max((last - today).days, 0)
    lines = [f"# {op['title']} 준비"]
    for i, task in enumerate(tasks):
        day = today + timedelta(days=min(round(room * i / len(tasks)), room))
        lines.append(f"- [ ] {day.isoformat()} {task}")
    return "\n".join([*lines, f"- [ ] {last.isoformat()} 지원서 제출"])


def _draft(me: dict, op: dict, gap: dict) -> str:
    used = gap["required_matched"] + gap["preferred_matched"]
    projects = "\n".join(f"- {p}" for p in me["projects"]) or "- [여기에 경험을 적어 주세요]"
    skills = f"이 과정에서 {', '.join(used)} 역량을 썼습니다." if used else "[이 경험에서 쓴 역량을 적어 주세요]"
    return (
        f"# {op['organization']} {op['title']}\n\n"
        "## 지원 동기\n[왜 이곳인지 두세 문장으로 적어 주세요]\n\n"
        f"## 관련 경험\n{projects}\n{skills}\n\n"
        "## 하고 싶은 일\n[들어가서 해 보고 싶은 일을 적어 주세요]\n"
    )
