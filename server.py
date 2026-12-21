# 담당 C · UI & 이벤트 — 화면용 API 서버 (FastAPI)
# 실행:  uvicorn server:app --port 8000   →  http://localhost:8000
# 화면(static/index.html)은 이 서버가 있으면 실제 에이전트 결과를, 없으면 내장 예시 데이터를 보여 준다.
#
# 엔드포인트 (노션 "(중요*)파일 형식" 10번)
#   GET  /api/meta                 실시간 실행 가능 여부, 사용자 목록, 재생할 이벤트 목록
#   GET  /api/state?user=U01       사용자 프로필, 관심·지원 공고, 준비 일정, 판단 기록
#   POST /api/run        {event_id} 또는 {event}   이벤트 실행 → 판단 또는 승인 대기
#   POST /api/decide     {thread_id, choices}       승인 / 수정 / 거절 후 이어서 실행
#   POST /api/step       {user, opp, step_id, done} 준비 일정 완료 체크 (사용자 직접 입력)
#   POST /api/decline    {event_id, user, opp, reason}  추천 자체를 "관심 없어요"
#   POST /api/profile    {user, changes}            스펙 저장 (database.update_user_profile)
#   GET  /api/logs?user=U01         평가 로그(JSONL) 내용
#   POST /api/reset                 DB와 로그를 처음 상태로 (시연 다시 찍을 때)
import itertools
import json
import os
import queue
import threading
import time
import traceback
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

ROOT = Path(__file__).resolve().parent


def _fresh_run_dir():
    """시연용 DB·출력·로그를 runs/<id>/에 새로 만든다. CAREER_DB를 직접 지정했으면 그대로 쓴다."""
    if os.getenv("CAREER_DB_FIXED"):
        return
    run = ROOT / "runs" / uuid.uuid4().hex[:8]
    run.mkdir(parents=True, exist_ok=True)
    os.environ["CAREER_DB"] = str(run / "career.sqlite3")
    os.environ["CAREER_OUTPUT_DIR"] = str(run / "outputs")
    os.environ["CAREER_LOG"] = str(run / "run.jsonl")
    print(f"[러비] 이번 실행 기록: {run / 'run.jsonl'}  (채점: python evaluate.py {run / 'run.jsonl'})", flush=True)


if not os.getenv("CAREER_DB"):
    _fresh_run_dir()
else:
    os.environ["CAREER_DB_FIXED"] = "1"

import database  # noqa: E402
import events  # noqa: E402
import logger  # noqa: E402

database.init_db()
app = FastAPI(title="러비 API")
RUNNER = events.EventRunner()


def live() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY")) or RUNNER._agent is not None


def _users():
    with database.connection() as db:
        return [json.loads(r["body"]) for r in db.execute("SELECT body FROM users ORDER BY id")]


def _opps():
    with database.connection() as db:
        return {r["id"]: json.loads(r["body"]) for r in db.execute("SELECT id, body FROM opportunities")}


def _opp_card(o: dict) -> dict:
    keys = ("opportunity_id", "organization", "title", "kind", "goal", "deadline", "windows",
            "required_skills", "preferred_skills", "source_url", "documents")
    return {k: o.get(k) for k in keys}


@app.get("/api/meta")
def meta():
    done = {r["event_id"] for r in logger.read()}
    evs = [{**e, "done": e["event_id"] in done} for e in events.load_events()]
    return {"live": live(), "users": [{"user_id": u["user_id"], "name": u["name"]} for u in _users()],
            "events": evs, "opportunities": {k: _opp_card(v) for k, v in _opps().items()},
            "log_path": os.path.relpath(logger.log_path(), ROOT)}


@app.get("/api/state")
def state(user: str):
    opps = _opps()
    with database.connection() as db:
        try:
            profile = database.fetch(db, "users", user)
        except KeyError:
            raise HTTPException(404, "없는 사용자")
        applied = [r["opp"] for r in db.execute("SELECT opp FROM applications WHERE user=?", (user,))]
        plan_opps = [r["opp"] for r in db.execute("SELECT DISTINCT opp FROM plan_steps WHERE user=?", (user,))]
        # 사용자가 승인해서 실제로 저장된 작업이 있는 공고 (초안·계획·지원 목록 등)
        done_work = {}
        for r in db.execute("SELECT opp, tool FROM requests WHERE user=? AND state IN ('approved','done') ORDER BY rowid", (user,)):
            done_work.setdefault(r["opp"], []).append(r["tool"])
        plans = [{"opportunity": _opp_card(opps[o]), "steps": database.plan_steps(db, user, o)} for o in plan_opps]
        outcomes = [dict(r) for r in db.execute(
            "SELECT o.event, o.opp, o.decision, r.reason FROM outcomes o LEFT JOIN outcome_reasons r "
            "ON r.event=o.event AND r.user=o.user AND r.opp=o.opp WHERE o.user=? ORDER BY o.rowid", (user,))]
    logs = logger.read(user)
    ran = {e["event_id"]: e for e in events.load_events()}
    as_of = max((ran[r["event_id"]]["occurred_at"] for r in logs if r["event_id"] in ran), default=None)
    # 러비가 추천은 했지만 사용자가 아직 답하지 않은 것 (승인 대기). 화면은 추천 카드로 먼저 보여 준다.
    pending = [_clean(s["view"]) for s in RUNNER.sessions.values()
               if s["event"]["user_id"] == user and not s.get("done") and s.get("pending") and s.get("view")]
    active = [{"opportunity": _opp_card(opps[o]), "tools": t} for o, t in done_work.items() if o in opps]
    return {"profile": profile, "pending": pending, "active": active, "applications": [_opp_card(opps[o]) for o in applied],
            "watchlist": [_opp_card(opps[o]) for o in profile.get("watchlist", []) if o in opps],
            "plans": plans, "outcomes": outcomes, "logs": logs, "as_of": as_of}


class RunBody(BaseModel):
    event_id: str | None = None
    event: dict | None = None


def _resolve(body: "RunBody") -> dict:
    """이벤트 ID(채점용·시연용) 또는 직접 만든 이벤트를 실행할 이벤트 하나로 정한다. 중복이면 막는다."""
    if not live():
        raise HTTPException(503, ".env에 ANTHROPIC_API_KEY가 없어서 에이전트를 실행할 수 없어요")
    if body.event_id:
        ev = next((e for e in events.load_events() if e["event_id"] == body.event_id), None)
        if ev is None:
            raise HTTPException(404, "없는 이벤트")
        # 같은 이벤트를 두 번 실행하면 판단 카드와 평가 로그가 중복된다
        pending = RUNNER.waiting(ev["event_id"])
        if pending:
            return _clean(pending)
        if any(r["event_id"] == ev["event_id"] for r in logger.read()) or \
                any(i["event"]["event_id"] == ev["event_id"] and i["status"] in ("queued", "running") for i in INBOX):
            raise HTTPException(409, f"{ev['event_id']}은 이미 받은 이벤트예요. 다시 하려면 '처음 상태로 되돌리기'를 눌러 주세요")
        return ev
    if body.event:
        # 화면에서 만든 이벤트(예: 밀린 일정 확인 요청). ID가 채점용과 겹치지 않게 L- 접두사를 붙인다.
        ev = {**body.event, "event_id": "L-" + uuid.uuid4().hex[:6]}
        try:
            return events.validate(ev)
        except ValueError as e:
            raise HTTPException(400, str(e))
    raise HTTPException(400, "event_id 또는 event가 필요해요")


@app.post("/api/run")
def run(body: RunBody):
    """이벤트를 바로 실행하고 결과를 기다려서 돌려준다 (테스트·CLI용)."""
    ev = _resolve(body)
    if "thread_id" in ev:          # 승인 대기 중인 같은 이벤트
        return ev
    try:
        return _clean(RUNNER.start(ev))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


# ---------- 공고 패킷 받기: 밖에서 이벤트를 보내면 서버가 혼자 판단한다 ----------
# POST /api/events 는 바로 202로 답하고, 판단은 백그라운드에서 순서대로 한다.
# 화면은 GET /api/inbox 를 2초마다 확인해서, 러비가 "알리기로" 판단한 것만 배너로 띄운다.
INBOX: list[dict] = []
_Q: "queue.Queue[dict]" = queue.Queue()
_seq = itertools.count(1)


TRANSIENT = ("overloaded", "529", "429", "rate", "timeout", "timed out", "connection", "503", "502", "locked")


def _worker():
    while True:
        item = _Q.get()
        item["status"] = "running"
        for attempt in range(3):          # 일시적인 오류(서버 혼잡·요청 한도·연결)는 잠깐 쉬고 다시 시도
            try:
                view = _clean(RUNNER.start(item["event"]))
                item["view"], item["status"] = view, view["status"]
                item.pop("error", None)
                break
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"
                print(f"[러비] {item['event']['event_id']} 처리 실패 ({attempt + 1}/3): {msg}", flush=True)
                traceback.print_exc()
                item["error"] = msg
                if attempt < 2 and any(t in msg.lower() for t in TRANSIENT):
                    time.sleep(5 * (attempt + 1))
                    continue
                item["status"] = "error"
                break


threading.Thread(target=_worker, daemon=True).start()


@app.post("/api/events", status_code=202)
def receive(body: RunBody):
    ev = _resolve(body)
    if "thread_id" in ev:
        raise HTTPException(409, f"{ev['event']['event_id']}은 답을 기다리는 중이에요")
    item = {"seq": next(_seq), "event": ev, "status": "queued"}
    INBOX.append(item)
    _Q.put(item)
    return {"seq": item["seq"], "event_id": ev["event_id"], "status": "queued"}


@app.get("/api/inbox")
def inbox(after: int = 0):
    return [i for i in INBOX if i["seq"] > after]


class DecideBody(BaseModel):
    thread_id: str
    choices: list[dict]


@app.post("/api/decide")
def decide(body: DecideBody):
    try:
        return _clean(RUNNER.decide(body.thread_id, body.choices))
    except (ValueError, KeyError, PermissionError) as e:
        raise HTTPException(400, str(e))


class StepBody(BaseModel):
    user: str
    opp: str
    step_id: int
    done: bool


@app.post("/api/step")
def step(body: StepBody):
    try:
        database.set_step_done(body.user, body.opp, body.step_id, body.done)
    except KeyError:
        raise HTTPException(404, "없는 단계")
    return {"ok": True}


class DeclineBody(BaseModel):
    event_id: str
    user: str
    opp: str
    reason: str


@app.post("/api/decline")
def decline(body: DeclineBody):
    # 판단(act) 기록과 겹치지 않게 같은 이벤트의 "관심 없어요"는 별도 키로 남긴다.
    try:
        database.record_outcome(body.event_id + "-declined", body.user, body.opp, "declined", reason=body.reason)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


class ProfileBody(BaseModel):
    user: str
    changes: dict


@app.post("/api/profile")
def profile(body: ProfileBody):
    try:
        return database.update_user_profile(body.user, body.changes)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/logs")
def logs(user: str | None = None):
    return logger.read(user)


@app.post("/api/reset")
def reset():
    if os.getenv("CAREER_DB_FIXED"):
        raise HTTPException(400, "CAREER_DB를 직접 지정한 경우에는 초기화하지 않아요")
    _fresh_run_dir()
    database.init_db()
    RUNNER.sessions.clear()
    INBOX.clear()
    return {"ok": True}


def _clean(view: dict) -> dict:
    """LangChain 객체가 섞이지 않게 JSON으로 보낼 수 있는 값만 남긴다."""
    return json.loads(json.dumps(view, ensure_ascii=False, default=str))


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(ROOT / "static" / "assets" / "favicon.ico")


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/assets", StaticFiles(directory=ROOT / "static" / "assets"), name="assets")
