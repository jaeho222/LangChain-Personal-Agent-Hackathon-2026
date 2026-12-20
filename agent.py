# 담당 A · AI Agent — Deep Agent 생성과 이벤트 실행
import json
import os
import re
import uuid

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

from approval import build_interrupt_on, get_checkpointer, pending_approvals
from prompts import SYSTEM_PROMPT

load_dotenv()

# 모델 ID는 환경변수로 뺀다. 안 되면 .env의 CAREER_AGENT_MODEL만 바꾸면 된다.
MODEL = os.getenv("CAREER_AGENT_MODEL", "anthropic:claude-sonnet-4-6")


def _load_tools():
    """Tool 공급원. 합의 전에는 mock, 합의 후에는 김님의 tools.py를 쓴다."""
    if os.getenv("USE_MOCK_TOOLS", "1") == "1":
        from mock_tools import ALL_TOOLS
    else:
        from tools import ALL_TOOLS  # B가 만들 모듈. ALL_TOOLS 이름은 합의 사항.
    return ALL_TOOLS


def build_agent(checkpointer=None, tools=None, model=None):
    from deepagents import create_deep_agent

    return create_deep_agent(
        model=model or MODEL,
        tools=tools or _load_tools(),
        system_prompt=SYSTEM_PROMPT,
        interrupt_on=build_interrupt_on(),
        checkpointer=checkpointer or get_checkpointer(),
        name="career-agent",
    )


def event_to_message(event: dict) -> HumanMessage:
    """이벤트(dict)를 에이전트 입력 메시지로 바꾼다.
    event 예: {"event_id": "...", "type": "NEW_OPPORTUNITY", "user_id": "user_a", "payload": {"opportunity_id": "opp_001"}}"""
    return HumanMessage(content="다음 이벤트가 발생했습니다. 처리하세요.\n" + json.dumps(event, ensure_ascii=False))


def parse_decision(text: str) -> dict | None:
    """최종 메시지 끝의 ```json 블록에서 판단 결과를 꺼낸다. 없으면 None."""
    blocks = re.findall(r"```json\s*(\{.*?\})\s*```", text or "", flags=re.S)
    if not blocks:
        return None
    try:
        return json.loads(blocks[-1])
    except json.JSONDecodeError:
        return None


def run_event(agent, event: dict, thread_id: str | None = None) -> dict:
    """이벤트 하나를 실행한다. 반환:
    {"thread_id", "status": "done" | "waiting_approval", "pending": [...], "decision": {...} | None, "raw": result}
    status가 waiting_approval이면 approval.make_resume(...)으로 resume_event()를 호출한다."""
    thread_id = thread_id or f"{event.get('event_id', 'evt')}-{uuid.uuid4().hex[:6]}"
    config = {"configurable": {"thread_id": thread_id}}
    result = agent.invoke({"messages": [event_to_message(event)]}, config=config)
    return _summarize(result, thread_id)


def resume_event(agent, thread_id: str, resume_command) -> dict:
    """승인/거절 결과로 중단된 실행을 이어간다."""
    config = {"configurable": {"thread_id": thread_id}}
    result = agent.invoke(resume_command, config=config)
    return _summarize(result, thread_id)


def _summarize(result: dict, thread_id: str) -> dict:
    pending = pending_approvals(result)
    final_text = ""
    msgs = result.get("messages", [])
    if msgs:
        c = msgs[-1].content
        final_text = c if isinstance(c, str) else "".join(b.get("text", "") for b in c if isinstance(b, dict))
    return {
        "thread_id": thread_id,
        "status": "waiting_approval" if pending else "done",
        "pending": pending,
        "decision": None if pending else parse_decision(final_text),
        "final_text": final_text,
        "raw": result,
    }
