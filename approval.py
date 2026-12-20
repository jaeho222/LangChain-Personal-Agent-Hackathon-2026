# 담당 A · AI Agent — Human-in-the-loop (승인 처리)
# 쓰기 Tool 4개는 실행 전에 사용자 승인을 받는다. (interrupt_on + checkpointer)

from langchain_core.messages import HumanMessage  # noqa: F401  (agent.py에서 재사용)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

# 노션 Tool 표에서 "쓰기 → 승인 필요"로 표시된 4개
WRITE_TOOLS = [
    "create_application_plan",
    "save_application_draft",
    "add_application",
    "update_career_plan",
]


def build_interrupt_on() -> dict:
    """create_deep_agent(interrupt_on=...)에 넘길 설정. 승인/수정/거절 허용."""
    return {
        name: {
            "allowed_decisions": ["approve", "edit", "reject"],
            "description": f"[승인 필요] {name} 실행 전 확인",
        }
        for name in WRITE_TOOLS
    }


def get_checkpointer():
    """interrupt 후 이어서 실행하려면 checkpointer가 필수.
    개발/시연은 메모리 저장. 프로세스를 재시작해도 이어가야 하면 SqliteSaver로 교체."""
    return InMemorySaver()


def pending_approvals(result: dict) -> list[dict]:
    """agent.invoke() 결과에서 승인 대기 중인 쓰기 요청 목록을 꺼낸다. 없으면 빈 리스트.
    각 항목: {"name": Tool 이름, "args": 인자, "description": 설명}"""
    interrupts = result.get("__interrupt__") or []
    pending: list[dict] = []
    for it in interrupts:
        value = getattr(it, "value", it)
        for req in value.get("action_requests", []):
            pending.append(
                {
                    "name": req.get("name"),
                    "args": req.get("args", {}),
                    "description": req.get("description", ""),
                }
            )
    return pending


def make_resume(decisions: list[dict]) -> Command:
    """승인 결과를 Command로 만든다. decisions 길이는 pending_approvals 길이와 같아야 한다.
    예) [{"type": "approve"}] / [{"type": "reject", "message": "관심 없음"}]"""
    return Command(resume={"decisions": decisions})


def approve_all(n: int) -> Command:
    return make_resume([{"type": "approve"} for _ in range(n)])


def reject_all(n: int, message: str = "사용자가 거절했습니다.") -> Command:
    return make_resume([{"type": "reject", "message": message} for _ in range(n)])
