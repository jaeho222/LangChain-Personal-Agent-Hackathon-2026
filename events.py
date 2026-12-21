# 담당 C · UI & 이벤트 — 이벤트 재생기
# data/events.json(채점용, 수정 금지)과 data/demo_events.json(시연용)을 읽어 에이전트를 실행하고,
# 승인 대기·재개·평가 로그 기록까지 한 곳에서 처리한다. server.py(화면)와 CLI가 같이 쓴다.
#
# CLI
#   python events.py                 # 채점용 12개를 순서대로 재생, 승인 요청은 터미널에서 직접 선택
#   python events.py E02 E03         # 일부만
#   python events.py --auto          # 승인 요청을 모두 승인 (E10만 거절, tests/run_scenarios.py와 같은 선택)
#   python events.py --demo          # 시연용 이벤트(data/demo_events.json)까지 포함
import json
import sys
import threading
import uuid
from pathlib import Path

import database
import logger

ROOT = Path(__file__).resolve().parent
EVENT_TYPES = {"NEW_OPPORTUNITY", "DEADLINE_APPROACHING", "SKILL_GAP_DETECTED", "USER_PROFILE_UPDATED",
               "APPLICATION_RESULT", "DUPLICATE_EVENT", "PLAN_OVERDUE"}


def load_events(include_demo: bool = True) -> list[dict]:
    events = json.loads((ROOT / "data" / "events.json").read_text(encoding="utf-8"))
    for e in events:
        e["source"] = "scoring"
    demo = ROOT / "data" / "demo_events.json"
    if include_demo and demo.exists():
        for e in json.loads(demo.read_text(encoding="utf-8")):
            e["source"] = "demo"
            events.append(e)
    return events


def validate(event: dict) -> dict:
    """화면에서 만든 이벤트(예: 밀린 일정 확인 요청)도 같은 형식인지 확인한다."""
    for k in ("event_id", "type", "user_id", "opportunity_id", "occurred_at"):
        if not event.get(k):
            raise ValueError(f"이벤트에 {k}가 없어요")
    if event["type"] not in EVENT_TYPES:
        raise ValueError(f"알 수 없는 이벤트 종류: {event['type']}")
    if "+" not in event["occurred_at"][10:] and not event["occurred_at"].endswith("Z"):
        raise ValueError("occurred_at에 시간대(+09:00)가 필요해요")
    event.setdefault("payload", {})
    return event


class EventRunner:
    """이벤트 한 건의 실행 → (승인 대기 ↔ 재개) → 판단 기록 → 평가 로그 한 줄.
    승인 대기 중인 실행은 thread_id로 찾는다(화면 버튼이 나중에 눌리기 때문)."""

    def __init__(self, agent=None):
        self._agent = agent
        self.sessions: dict[str, dict] = {}
        self._lock = threading.Lock()

    @property
    def agent(self):
        if self._agent is None:
            import agent as agent_mod
            self._agent = agent_mod.build_agent()
        return self._agent

    def waiting(self, event_id: str) -> dict | None:
        """같은 이벤트가 승인 대기 중이면 그 화면 상태를 돌려준다(버튼을 두 번 눌러도 새로 실행하지 않음)."""
        for s in self.sessions.values():
            if s["event"]["event_id"] == event_id and not s.get("done") and s.get("pending"):
                return s.get("view")
        return None

    def start(self, event: dict) -> dict:
        import agent as agent_mod
        event = validate(dict(event))
        if event["type"] == "USER_PROFILE_UPDATED":
            # B 가이드: 프로필 변경은 C가 먼저 적용하고 에이전트를 부른다(사용자 본인 입력).
            database.update_user_facts(event["user_id"], event["payload"]["facts_patch"])
        before = agent_mod.business_snapshot()
        thread_id = f"{event['event_id']}-{uuid.uuid4().hex[:6]}"
        out = agent_mod.run_event(self.agent, event, thread_id=thread_id)
        self.sessions[thread_id] = {"event": event, "before": before, "approval": "none", "approvals": []}
        return self._after(out)

    def decide(self, thread_id: str, choices: list[dict]) -> dict:
        """choices[i]: {"type": "approve"} / {"type": "edit", "args": {...}} / {"type": "reject", "message": "..."}"""
        import agent as agent_mod
        from approval import decide
        with self._lock:   # 승인 버튼을 여러 번 눌러도 한 번만 처리
            s = self.sessions.get(thread_id)
            if not s or not s.get("pending") or s.get("deciding"):
                raise KeyError("이미 처리했거나 처리 중인 요청이에요")
            s["deciding"] = True
        try:
            return self._decide(s, thread_id, choices)
        finally:
            s["deciding"] = False

    def _decide(self, s: dict, thread_id: str, choices: list[dict]) -> dict:
        import agent as agent_mod
        from approval import decide
        decided = decide(s["event"]["event_id"], s["pending"], choices)
        s["approvals"].append([{"name": p["name"], "choice": c["type"]} for p, c in zip(s["pending"], choices)])
        s["approval"] = "approved" if "approved" in (s["approval"], decided["approval"]) else decided["approval"]
        out = agent_mod.resume_event(self.agent, thread_id, decided, s["event"])
        return self._after(out)

    def _after(self, out: dict) -> dict:
        import agent as agent_mod
        s = self.sessions[out["thread_id"]]
        s["pending"] = out["pending"]
        view = {"thread_id": out["thread_id"], "event": s["event"], "status": out["status"],
                "pending": out["pending"], "decision": out.get("decision"), "final_text": out.get("final_text", ""),
                "tool_calls": agent_mod.successful_tool_calls(out)}
        if out["status"] == "done":
            row = agent_mod.to_log_row(s["event"], out, s["approval"], s["before"], agent_mod.business_snapshot())
            if row["decision"] in ("act", "silent", "hold"):
                database.record_outcome(s["event"]["event_id"], s["event"]["user_id"],
                                        s["event"]["opportunity_id"], row["decision"])
            view["log"] = logger.append(row)
            s["done"] = True
        s["view"] = view
        return view


def _ask(pending: list[dict]) -> list[dict]:
    choices = []
    for p in pending:
        print(f"\n[승인 요청] {p['name']}  ({p['args'].get('user_id')}, {p['args'].get('opportunity_id')})")
        if p["args"].get("content"):
            print(p["args"]["content"])
        c = input("승인 y / 거절 n > ").strip().lower()
        choices.append({"type": "approve"} if c == "y" else {"type": "reject", "message": "사용자가 거절했습니다."})
    return choices


def main(argv: list[str]):
    auto = "--auto" in argv
    ids = [a for a in argv if not a.startswith("--")]
    database.init_db()
    events = [e for e in load_events(include_demo="--demo" in argv or any(i.startswith("D") for i in ids))
              if not ids or e["event_id"] in ids]
    runner = EventRunner()
    for ev in events:
        out = runner.start(ev)
        while out["status"] == "waiting_approval":
            if auto:
                c = {"type": "reject", "message": "QA 직무는 지금 관심 없어요"} if ev["event_id"] == "E10" else {"type": "approve"}
                choices = [c] * len(out["pending"])
            else:
                choices = _ask(out["pending"])
            out = runner.decide(out["thread_id"], choices)
        log = out.get("log", {})
        print(f"{ev['event_id']} {ev['type']:<22} {log.get('decision') or '?':<6} {log.get('approval', ''):<9} {log.get('reason', '')}")
    print(f"\n로그: {logger.log_path()}   채점: python evaluate.py {logger.log_path()}")


if __name__ == "__main__":
    main(sys.argv[1:])
