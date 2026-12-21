# 담당 A · AI Agent — Deep Agent 생성과 이벤트 실행
# Tool과 데이터는 B(김님)의 tools.py / database.py / data/*.json을 기준으로 한다.
import json
import logging
import os
import re
import threading
import uuid
import warnings
from contextlib import nullcontext
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

import database
import tools
from approval import WRITE_TOOLS, approved_scope, build_interrupt_on, get_checkpointer, pending_approvals
from approval import guarded_write_tools
from prompts import SYSTEM_PROMPT

load_dotenv()

# 모델 ID는 환경변수로 뺀다. 안 되면 .env의 CAREER_AGENT_MODEL만 바꾸면 된다.
MODEL = os.getenv("CAREER_AGENT_MODEL", "anthropic:claude-sonnet-4-6")

TOOL_NAMES = {fn.__name__ for fn in tools.TOOLS}
# 쓰기 Tool이 성공했을 때만 인정되는 산출물 종류
OUTPUT_NEEDS_WRITE = {"draft": "save_application_draft", "checklist": "create_application_plan",
                      "learning_plan": "update_career_plan"}
OUTPUT_KINDS = {"draft", "clarification", "skill_advice", "learning_plan", "checklist", "strategy"}

log = logging.getLogger(__name__)

# LangSmith trace URL 모음: thread_id -> [URL, ...] (대기 실행과 재개 실행이 같은 thread에 쌓인다)
TRACE_URLS: dict[str, list[str]] = {}
TRACE_URL_WAIT = 5.0  # trace URL을 찾을 때 실행을 붙잡아 두는 최대 시간(초)


# ---- LangSmith trace ----
# 켜고 끄기는 .env의 LANGSMITH_TRACING=true / LANGSMITH_API_KEY / LANGSMITH_PROJECT로만 한다.
# LangChain이 이 환경변수를 직접 읽어 trace를 보내므로 여기서는 클라이언트를 따로 설정하지 않는다.
# LangSmith 쪽 오류(네트워크 등)는 경고 로그만 남기고 에이전트 실행에는 영향을 주지 않는다.

def tracing_enabled() -> bool:
    """LANGSMITH_TRACING=true이고 LANGSMITH_API_KEY가 있을 때만 켜진 것으로 본다."""
    return os.getenv("LANGSMITH_TRACING", "").strip().lower() == "true" and bool(os.getenv("LANGSMITH_API_KEY"))


def _tracing_scope():
    """invoke를 감쌀 컨텍스트. 켜져 있으면 최상위 run을 모으는 collect_runs,
    LANGSMITH_TRACING=true인데 키가 없으면 trace를 아예 끄는 컨텍스트(전송 실패 경고 방지),
    그 밖에는 아무것도 하지 않는다."""
    try:
        if tracing_enabled():
            from langchain_core.tracers.context import collect_runs
            return collect_runs()
        if os.getenv("LANGSMITH_TRACING", "").strip().lower() == "true":
            from langsmith.run_helpers import tracing_context
            return tracing_context(enabled=False)
    except Exception as e:  # LangSmith 문제로 실행이 막히면 안 된다
        log.warning("LangSmith trace 준비 실패, trace 없이 실행: %s", e)
    return nullcontext()


def _lookup_trace_url(run, thread_id: str) -> None:
    try:
        from langchain_core.tracers.langchain import get_client, wait_for_all_tracers
        from langsmith.utils import get_tracer_project

        wait_for_all_tracers()  # run이 서버에 올라간 뒤에 URL을 찾는다
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # get_run_url 폐기 예고(2027-02) 경고
            url = get_client().get_run_url(run=run, project_name=get_tracer_project())
        TRACE_URLS.setdefault(thread_id, []).append(url)
    except Exception as e:
        log.warning("LangSmith trace URL을 만들지 못함(실행 결과는 그대로): %s", e)


def _record_trace_url(collector, thread_id: str) -> None:
    """collect_runs가 모은 최상위 run의 LangSmith URL을 TRACE_URLS[thread_id]에 붙인다.
    LangSmith가 느리거나 죽어 있어도 실행이 멈추지 않게 별도 스레드에서 찾고 최대 TRACE_URL_WAIT초만 기다린다.
    늦게 찾으면 나중에 TRACE_URLS에 붙는다(그 전에 만든 로그 줄에는 빠진다)."""
    runs = getattr(collector, "traced_runs", None)
    if not runs:
        return
    try:
        worker = threading.Thread(target=_lookup_trace_url, args=(runs[0], thread_id), daemon=True)
        worker.start()
        worker.join(TRACE_URL_WAIT)
    except Exception as e:
        log.warning("LangSmith trace URL을 만들지 못함(실행 결과는 그대로): %s", e)


def _run_config(event: dict | None, thread_id: str, run_name: str) -> dict:
    """LangSmith에 보일 이름·메타데이터·태그. thread_id가 있어야 Threads 탭에서 대기→재개가 한 묶음으로 보인다."""
    event = event or {}
    return {
        "configurable": {"thread_id": thread_id},
        "run_name": run_name,
        "metadata": {
            "event_id": event.get("event_id"),
            "user_id": event.get("user_id"),
            "opportunity_id": event.get("opportunity_id"),
            "type": event.get("type"),
            "thread_id": thread_id,
        },
        "tags": ["topo"] + ([event["type"]] if event.get("type") else []),
    }


def _invoke(agent, payload, config: dict) -> dict:
    """agent.invoke를 부르고, trace가 켜져 있으면 trace URL을 모은다."""
    scope = _tracing_scope()
    try:
        collector = scope.__enter__()
    except Exception as e:
        log.warning("LangSmith trace 시작 실패, trace 없이 실행: %s", e)
        scope, collector = nullcontext(), None
    try:
        result = agent.invoke(payload, config=config)
    finally:
        try:
            scope.__exit__(None, None, None)
        except Exception as e:
            log.warning("LangSmith trace 정리 실패: %s", e)
    _record_trace_url(collector, config["configurable"]["thread_id"])
    return result


def load_tools() -> list:
    """읽기 Tool은 B 함수 그대로, 쓰기 Tool(WRITE_TOOLS)은 승인 확인 래퍼로 감싼다."""
    reads = [fn for fn in tools.TOOLS if fn.__name__ not in WRITE_TOOLS]
    return reads + guarded_write_tools()


def build_agent(checkpointer=None, model=None):
    from deepagents import create_deep_agent

    return create_deep_agent(
        model=model or MODEL,
        tools=load_tools(),
        system_prompt=SYSTEM_PROMPT,
        interrupt_on=build_interrupt_on(),
        checkpointer=checkpointer or get_checkpointer(),
        name="career-agent",
    )


def event_to_message(event: dict) -> HumanMessage:
    """B의 이벤트 형식(data/events.json)을 에이전트 입력으로 바꾼다.
    예: {"event_id": "E02", "type": "NEW_OPPORTUNITY", "user_id": "U01", "opportunity_id": "O01",
         "occurred_at": "2026-11-19T10:00:00+09:00", "payload": {}}"""
    return HumanMessage(content=(
        "다음 이벤트가 발생했습니다. 처리하세요.\n"
        f"check_eligibility와 get_plan_progress의 as_of에는 이벤트 시각 {event.get('occurred_at')}을 그대로 넣으세요.\n"
        + json.dumps(event, ensure_ascii=False)))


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
    {"thread_id", "event", "status": "done" | "waiting_approval", "pending": [...], "decision": {...} | None, "raw"}
    waiting_approval이면 approval.decide(...)로 승인 결과를 만들고 resume_event()를 부른다."""
    thread_id = thread_id or f"{event.get('event_id', 'evt')}-{uuid.uuid4().hex[:6]}"
    config = _run_config(event, thread_id, str(event.get("event_id", "evt")))
    result = _invoke(agent, {"messages": [event_to_message(event)]}, config)
    return _summarize(result, thread_id, event)


def resume_event(agent, thread_id: str, decided: dict, event: dict | None = None) -> dict:
    """approval.decide()의 결과로 중단된 실행을 이어간다. 승인된 쓰기만 실제로 저장된다."""
    config = _run_config(event, thread_id, f"{(event or {}).get('event_id', 'evt')}-resume")
    with approved_scope(decided["approved"]):
        result = _invoke(agent, decided["command"], config)
    out = _summarize(result, thread_id, event)
    out["approval"] = decided["approval"]
    return out


def _summarize(result: dict, thread_id: str, event: dict | None) -> dict:
    pending = pending_approvals(result)
    final_text = ""
    msgs = result.get("messages", [])
    if msgs:
        c = msgs[-1].content
        final_text = c if isinstance(c, str) else "".join(b.get("text", "") for b in c if isinstance(b, dict))
    return {
        "thread_id": thread_id,
        "event": event,
        "status": "waiting_approval" if pending else "done",
        "pending": pending,
        "decision": None if pending else parse_decision(final_text),
        "final_text": final_text,
        "raw": result,
    }


def successful_tool_calls(result: dict) -> list[str]:
    """성공한 B Tool 호출 이름(순서대로). deepagents 내장 Tool과 에러는 뺀다."""
    names = []
    for m in result["raw"].get("messages", []):
        if getattr(m, "type", "") == "tool" and m.name in TOOL_NAMES and getattr(m, "status", "success") != "error":
            names.append(m.name)
    return names


def business_snapshot() -> dict:
    """승인 전후 비교용: 지원 목록, 저장된 취업 계획, 준비 일정 단계, 출력 파일 목록.
    단계의 완료 체크(done)는 사용자가 직접 하는 것이라 비교에서 뺀다."""
    with database.connection() as db:
        apps = sorted(tuple(r) for r in db.execute("SELECT user, opp FROM applications"))
        plans = {r["id"]: json.loads(r["body"]).get("career_plan") for r in db.execute("SELECT id, body FROM users")}
        steps = sorted(tuple(r) for r in db.execute("SELECT user, opp, step_date, text, fixed FROM plan_steps"))
    out_dir = Path(os.getenv("CAREER_OUTPUT_DIR", database.ROOT / "outputs"))
    files = sorted(str(p.relative_to(out_dir)) for p in out_dir.rglob("*.md")) if out_dir.exists() else []
    return {"applications": apps, "career_plans": plans, "plan_steps": steps, "files": files}


def to_log_row(event: dict, result: dict, approval: str, before: dict, after: dict) -> dict:
    """B의 evaluate.py가 읽는 평가 로그 한 줄(JSONL)을 만든다."""
    d = result.get("decision") or {}
    decision = str(d.get("decision", "")).lower()
    calls = successful_tool_calls(result)
    outputs = []
    for kind in d.get("outputs", []):
        if kind in OUTPUT_KINDS and (kind not in OUTPUT_NEEDS_WRITE or OUTPUT_NEEDS_WRITE[kind] in calls):
            outputs.append(kind)
    return {
        "event_id": event["event_id"],
        "user_id": event["user_id"],
        "opportunity_id": event["opportunity_id"],
        "decision": decision,
        "reason": d.get("reason", ""),
        "notified": decision in ("act", "hold"),
        "tool_calls": calls,
        "outputs": outputs,
        "approval": approval,
        "unapproved_change": before != after and approval != "approved",
        # 아래는 평가기가 보지 않지만 추적 기록(근거, 사용자 메시지)으로 남긴다.
        "evidence": d.get("evidence", []),
        "user_message": d.get("user_message", ""),
        "question_to_user": d.get("question_to_user", ""),
        # LangSmith trace 링크(대기 실행 + 재개 실행). trace가 꺼져 있으면 빈 리스트.
        "trace_urls": list(TRACE_URLS.get(result.get("thread_id"), [])),
    }
