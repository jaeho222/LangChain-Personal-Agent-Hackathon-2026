# API 키 없이 돌리는 오프라인 테스트: 가짜 모델로 Tool 호출 → 승인 중단 → 승인/거절 흐름을 검증한다.
# 실행: python -m pytest tests/test_offline_hitl.py -q   (career-agent/ 폴더에서)
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["USE_MOCK_TOOLS"] = "1"

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

import agent as agent_mod
from approval import approve_all, reject_all


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def _tc(name, args, i):
    return {"name": name, "args": args, "id": f"call_{i}", "type": "tool_call"}


DECISION = {
    "decision": "ACT", "reason": "자격·일정 모두 통과", "evidence": [{"tool": "check_eligibility", "finding": "eligible=true"}],
    "user_message": "지원 체크리스트를 만들었습니다.", "question_to_user": "",
}
FINAL = "정리했습니다.\n```json\n" + json.dumps(DECISION, ensure_ascii=False) + "\n```"
EVENT = {"event_id": "e1", "type": "NEW_OPPORTUNITY", "user_id": "user_b", "payload": {"opportunity_id": "opp_001"}}


def _agent(script):
    return agent_mod.build_agent(model=ScriptedModel(messages=iter(script)))


def test_read_only_runs_without_interrupt():
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("get_user_profile", {"user_id": "user_b"}, 1)]),
        AIMessage(content=FINAL.replace("ACT", "SILENT")),
    ])
    out = agent_mod.run_event(ag, EVENT)
    assert out["status"] == "done"
    assert out["decision"]["decision"] == "SILENT"


def test_write_tool_waits_for_approval_then_runs():
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("create_application_plan", {"user_id": "user_b", "opportunity_id": "opp_001", "checklist": ["서류"]}, 1)]),
        AIMessage(content=FINAL),
    ])
    out = agent_mod.run_event(ag, EVENT, thread_id="t-approve")
    assert out["status"] == "waiting_approval"
    assert out["pending"][0]["name"] == "create_application_plan"
    done = agent_mod.resume_event(ag, "t-approve", approve_all(len(out["pending"])))
    assert done["status"] == "done"
    tool_msgs = [m for m in done["raw"]["messages"] if m.type == "tool"]
    assert any("saved" in str(m.content) and m.status != "error" for m in tool_msgs)


def test_reject_does_not_execute_write_tool():
    ag = _agent([
        AIMessage(content="", tool_calls=[_tc("add_application", {"user_id": "user_b", "opportunity_id": "opp_001"}, 1)]),
        AIMessage(content=FINAL),
    ])
    out = agent_mod.run_event(ag, EVENT, thread_id="t-reject")
    assert out["status"] == "waiting_approval"
    done = agent_mod.resume_event(ag, "t-reject", reject_all(1, "관심 없음"))
    assert done["status"] == "done"
    tool_msgs = [m for m in done["raw"]["messages"] if m.type == "tool"]
    assert not any('"saved": true' in str(m.content).lower() for m in tool_msgs)
