# 담당 A · AI Agent — Human-in-the-loop (승인 처리)
# 쓰기 Tool(WRITE_TOOLS)은 실행 전에 멈추고, 사용자가 승인한 호출만 B의 tools.py로 실행된다.
#
# 흐름 (B-연동가이드.md "승인 연결 예시" 기준)
#   1) 에이전트가 쓰기 Tool을 부르면 interrupt_on 때문에 멈춘다.  -> pending_approvals()
#   2) UI 버튼 클릭 시 decide()가 database.propose() + database.review()로 승인/거절을 DB에 남긴다.
#   3) resume 시 승인된 호출만 tools.approved_call(request_id) 안에서 실행된다. -> guarded_write_tools()

import functools
from contextlib import contextmanager
from contextvars import ContextVar

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import database
import tools

WRITE_TOOLS = [
    "create_application_plan",
    "save_application_draft",
    "add_application",
    "update_career_plan",
    "reschedule_plan",
]

# (tool, user_id, opportunity_id, encoded content) -> 승인된 request_id
_approved: ContextVar[dict] = ContextVar("approved_requests", default={})


def _key(name: str, args: dict):
    content = None if name == "add_application" else args.get("content")
    return (name, args.get("user_id"), args.get("opportunity_id"), database.encode(content))


def build_interrupt_on() -> dict:
    """create_deep_agent(interrupt_on=...)에 넘길 설정. 승인/수정/거절 허용."""
    return {
        name: {
            "allowed_decisions": ["approve", "edit", "reject"],
            "description": f"[승인 필요] {name} 실행 전 확인",
        }
        for name in WRITE_TOOLS
    }


def guarded_write_tools() -> list:
    """B의 쓰기 Tool을 같은 이름·인자로 감싼다.
    resume 중에 사용자가 승인한 정확한 인자일 때만 approved_call 안에서 실행된다.
    승인 기록이 없으면 B가 PermissionError를 낸다(= 승인 없는 변경 불가)."""

    def wrap(fn):
        @functools.wraps(fn)
        def wrapper(**kwargs):
            request_id = _approved.get().get(_key(fn.__name__, kwargs))
            if request_id is None:
                raise PermissionError("이 사용자·공고·내용에 대한 승인이 필요합니다.")
            with tools.approved_call(request_id):
                return fn(**kwargs)

        return wrapper

    return [wrap(getattr(tools, name)) for name in WRITE_TOOLS]


def get_checkpointer():
    """interrupt 후 이어서 실행하려면 checkpointer가 필수. 시연은 메모리 저장."""
    return InMemorySaver()


def pending_approvals(result: dict) -> list[dict]:
    """agent.invoke() 결과에서 승인 대기 중인 쓰기 요청 목록. 없으면 빈 리스트.
    각 항목: {"name": Tool 이름, "args": 인자, "description": 설명}"""
    pending: list[dict] = []
    for it in result.get("__interrupt__") or []:
        value = getattr(it, "value", it)
        for req in value.get("action_requests", []):
            pending.append({"name": req.get("name"), "args": req.get("args", {}),
                            "description": req.get("description", "")})
    return pending


def decide(event_id: str, pending: list[dict], choices: list[dict]) -> dict:
    """UI 버튼 클릭을 받아 승인 기록을 남기고 resume 정보를 만든다.
    choices[i]는 pending[i]에 대한 사용자 선택:
      {"type": "approve"}
      {"type": "edit", "args": {...수정된 인자...}}   # 예: 초안 content 수정
      {"type": "reject", "message": "거절 사유"}
    반환: {"command": Command, "approved": {...}, "approval": "approved"|"rejected"}"""
    if len(choices) != len(pending):
        raise ValueError("pending과 choices 길이가 달라요.")
    decisions, approved, any_ok = [], {}, False
    for req, choice in zip(pending, choices):
        name, args = req["name"], dict(req["args"])
        kind = choice["type"]
        if kind == "edit":
            args = {**args, **choice["args"]}
        content = None if name == "add_application" else args.get("content")
        ok = kind in ("approve", "edit")
        try:
            rid = database.propose(event_id, args["user_id"], args["opportunity_id"], name, content)
        except ValueError:
            # 실행할 수 없는 일정 변경은 승인할 수 없다. 그 거절만은 기록 없이 그대로 전달한다.
            if ok or name != "reschedule_plan":
                raise
            rid = None
        if rid is not None:
            database.review(rid, args["user_id"], approved=ok)
        if ok:
            any_ok = True
            approved[_key(name, args)] = rid
            decisions.append({"type": "approve"} if kind == "approve"
                             else {"type": "edit", "edited_action": {"name": name, "args": args}})
        else:
            decisions.append({"type": "reject", "message": choice.get("message", "사용자가 거절했습니다.")})
    return {"command": Command(resume={"decisions": decisions}), "approved": approved,
            "approval": "approved" if any_ok else "rejected"}


@contextmanager
def approved_scope(approved: dict):
    """resume 동안만 승인된 request_id를 쓰기 Tool에 보인다."""
    token = _approved.set(approved)
    try:
        yield
    finally:
        _approved.reset(token)
