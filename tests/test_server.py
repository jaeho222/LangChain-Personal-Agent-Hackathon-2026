# 담당 C — 화면 API(server.py)와 이벤트 재생기(events.py) 오프라인 테스트. API 키 없이 가짜 모델로 돈다.
# 실행: python -m pytest tests/test_server.py -q
import importlib
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def _tc(name, args, i):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{i}", "type": "tool_call"}])


def _final(decision, msg="", outputs=()):
    d = {"decision": decision, "reason": "테스트 근거", "evidence": [{"tool": "check_schedule", "finding": "clear"}],
         "user_message": msg, "question_to_user": "", "outputs": list(outputs)}
    return AIMessage(content="```json\n" + json.dumps(d, ensure_ascii=False) + "\n```")


PLAN = "- [ ] 2026-11-27 자기소개서 다듬기\n- [ ] 2026-11-28 지원서 제출"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREER_DB", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("CAREER_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("CAREER_LOG", str(tmp_path / "run.jsonl"))
    # PC에 .env가 있어도 키 없는 상태로 시작 (load_dotenv는 이미 있는 값을 덮어쓰지 않음)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    import server
    server = importlib.reload(server)
    from fastapi.testclient import TestClient
    return server, TestClient(server.app)


def _use(server, script):
    import agent as agent_mod
    server.RUNNER._agent = agent_mod.build_agent(model=ScriptedModel(messages=iter(script)))
    server.RUNNER.sessions.clear()


def test_meta_and_state_without_key(client):
    server, c = client
    m = c.get("/api/meta").json()
    assert m["live"] is False and len(m["users"]) == 3
    assert any(e["event_id"] == "D01" and e["source"] == "demo" for e in m["events"])
    assert c.post("/api/run", json={"event_id": "E02"}).status_code == 503
    s = c.get("/api/state", params={"user": "U01"}).json()
    assert s["profile"]["user_id"] == "U01" and s["watchlist"][0]["opportunity_id"] == "O01"


def test_approve_plan_then_check_step_and_reschedule(client):
    server, c = client
    _use(server, [
        _tc("create_application_plan", {"user_id": "U01", "opportunity_id": "O01", "content": PLAN}, 1),
        _final("ACT", "남은 할 일을 정리했어요", ["checklist"]),
        _tc("reschedule_plan", {"user_id": "U01", "opportunity_id": "O01",
                                "content": "2026-11-27 자기소개서 다듬기 -> 2026-11-28"}, 2),
        _final("ACT", "밀린 일정을 옮겼어요"),
    ])
    out = c.post("/api/run", json={"event_id": "E08"}).json()
    assert out["status"] == "waiting_approval" and out["pending"][0]["name"] == "create_application_plan"
    # 승인 전에는 저장되지 않는다
    assert c.get("/api/state", params={"user": "U01"}).json()["plans"] == []
    done = c.post("/api/decide", json={"thread_id": out["thread_id"], "choices": [{"type": "approve"}]}).json()
    assert done["status"] == "done" and done["log"]["approval"] == "approved"
    assert done["log"]["unapproved_change"] is False
    steps = c.get("/api/state", params={"user": "U01"}).json()["plans"][0]["steps"]
    assert [s["fixed"] for s in steps] == [False, True]
    # 완료 체크는 사용자 직접 입력
    assert c.post("/api/step", json={"user": "U01", "opp": "O01", "step_id": steps[0]["step_id"], "done": True}).status_code == 200
    c.post("/api/step", json={"user": "U01", "opp": "O01", "step_id": steps[0]["step_id"], "done": False})
    # 밀린 일정 확인 → 일정 조정 승인
    out = c.post("/api/run", json={"event_id": "D01"}).json()
    assert out["pending"][0]["name"] == "reschedule_plan"
    c.post("/api/decide", json={"thread_id": out["thread_id"], "choices": [{"type": "approve"}]})
    steps = c.get("/api/state", params={"user": "U01"}).json()["plans"][0]["steps"]
    assert steps[0]["date"] == "2026-11-28"
    logs = c.get("/api/logs", params={"user": "U01"}).json()
    assert [r["event_id"] for r in logs] == ["E08", "D01"]
    # 같은 이벤트 다시 실행은 막는다
    assert c.post("/api/run", json={"event_id": "E08"}).status_code == 409


def test_reject_keeps_state_and_decline_reason(client):
    server, c = client
    _use(server, [
        _tc("save_application_draft", {"user_id": "U01", "opportunity_id": "O01", "content": "# 초안"}, 1),
        _final("ACT", "초안을 만들었어요", ["draft"]),
    ])
    out = c.post("/api/run", json={"event_id": "E02"}).json()
    # 승인 대기 중에 다시 누르면 새로 실행하지 않고 같은 승인 창
    again = c.post("/api/run", json={"event_id": "E02"}).json()
    assert again["thread_id"] == out["thread_id"]
    done = c.post("/api/decide", json={"thread_id": out["thread_id"],
                                       "choices": [{"type": "reject", "message": "지금은 아니에요"}]}).json()
    assert done["log"]["approval"] == "rejected" and done["log"]["unapproved_change"] is False
    assert c.post("/api/decline", json={"event_id": "E02", "user": "U01", "opp": "O01", "reason": "분야가 안 맞아요"}).status_code == 200
    s = c.get("/api/state", params={"user": "U01"}).json()
    assert {"event": "E02-declined", "opp": "O01", "decision": "declined", "reason": "분야가 안 맞아요"} in s["outcomes"]


def test_screen_made_event_and_profile(client):
    server, c = client
    _use(server, [_final("SILENT")])
    ev = {"type": "PLAN_OVERDUE", "user_id": "U02", "opportunity_id": "O01", "occurred_at": "2026-12-21T09:00:00+09:00"}
    out = c.post("/api/run", json={"event": ev}).json()
    assert out["event"]["event_id"].startswith("L-") and out["log"]["decision"] == "silent"
    assert c.post("/api/run", json={"event": {**ev, "occurred_at": "2026-12-21T09:00:00"}}).status_code == 400
    p = c.post("/api/profile", json={"user": "U03", "changes": {"facts": {"year": 3}}}).json()
    assert p["facts"]["year"] == 3


def test_packet_inbox_judges_in_background(client):
    import time
    server, c = client
    _use(server, [
        _final("SILENT"),
        _tc("save_application_draft", {"user_id": "U01", "opportunity_id": "O01", "content": "# 초안"}, 1),
        _final("ACT", "잘 맞아요", ["draft"]),
    ])
    assert c.post("/api/events", json={"event_id": "E01"}).status_code == 202
    assert c.post("/api/events", json={"event_id": "E02"}).status_code == 202
    assert c.post("/api/events", json={"event_id": "E02"}).status_code == 409   # 처리 중인 같은 이벤트
    for _ in range(100):
        items = c.get("/api/inbox").json()
        if all(i["status"] not in ("queued", "running") for i in items):
            break
        time.sleep(0.05)
    st = {i["event"]["event_id"]: i for i in items}
    assert st["E01"]["status"] == "done" and st["E01"]["view"]["log"]["decision"] == "silent"
    assert st["E02"]["status"] == "waiting_approval"
    assert c.get("/api/state", params={"user": "U01"}).json()["pending"][0]["event"]["event_id"] == "E02"


def test_decide_only_once(client):
    server, c = client
    _use(server, [
        _tc("save_application_draft", {"user_id": "U01", "opportunity_id": "O01", "content": "# 초안"}, 1),
        _final("ACT", "잘 맞아요", ["draft"]),
    ])
    out = c.post("/api/run", json={"event_id": "E02"}).json()
    ok = c.post("/api/decide", json={"thread_id": out["thread_id"], "choices": [{"type": "approve"}]})
    again = c.post("/api/decide", json={"thread_id": out["thread_id"], "choices": [{"type": "approve"}]})
    assert ok.status_code == 200 and again.status_code == 400
    assert len(c.get("/api/logs").json()) == 1
    s = c.get("/api/state", params={"user": "U01"}).json()
    assert s["active"][0]["opportunity"]["opportunity_id"] == "O01" and "save_application_draft" in s["active"][0]["tools"]


def test_scoring_log_stays_clean_for_evaluate(client):
    import logger
    server, c = client
    logger.append({"event_id": "E01", "user_id": "U01"})
    logger.append({"event_id": "D01", "user_id": "U01"})
    logger.append({"event_id": "L-abc123", "user_id": "U01"})
    scoring = [json.loads(l)["event_id"] for l in logger.log_path().read_text(encoding="utf-8").splitlines()]
    assert scoring == ["E01"]
    assert [r["event_id"] for r in logger.read()] == ["E01", "D01", "L-abc123"]


def test_inbox_error_is_kept_and_event_can_be_resent(client, monkeypatch):
    import time
    server, c = client
    _use(server, [_final("SILENT")])
    calls = {"n": 0}
    real = server.RUNNER.start

    def flaky(ev):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")      # 일시적 오류가 아니면 바로 실패로 표시
        return real(ev)
    monkeypatch.setattr(server.RUNNER, "start", flaky)
    c.post("/api/events", json={"event_id": "E01"})
    for _ in range(100):
        items = c.get("/api/inbox").json()
        if items and items[-1]["status"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert items[-1]["status"] == "error" and "boom" in items[-1]["error"]
    # 실패한 이벤트는 기록에 없으니 다시 보낼 수 있다
    assert c.post("/api/events", json={"event_id": "E01"}).status_code == 202
