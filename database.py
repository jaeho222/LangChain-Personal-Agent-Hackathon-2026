"""SQLite storage and trusted UI entry points. Only tools.TOOLS go to the model."""
from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
WRITES = {"create_application_plan", "save_application_draft", "add_application", "update_career_plan",
          "reschedule_plan"}

# "- [ ] 2026-11-25 성적표 발급" (완료 표시 [x]도 허용)
PLAN_LINE = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s*(\d{4}-\d{2}-\d{2})\s+(.+?)\s*$")
# "2026-11-25 성적표 발급 -> 2026-11-26"
MOVE_LINE = re.compile(r"^\s*(?:[-*]\s*)?(\d{4}-\d{2}-\d{2})\s+(.+?)\s*->\s*(\d{4}-\d{2}-\d{2})\s*$")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


@contextmanager
def connection():
    path = Path(os.getenv("CAREER_DB", ROOT / "outputs" / "career.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def init_db():
    """Seed a new DB. Repeated starts preserve prior decisions and edits."""
    with connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS opportunities(id TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(
          id TEXT PRIMARY KEY, event TEXT NOT NULL, user TEXT REFERENCES users NOT NULL,
          opp TEXT REFERENCES opportunities NOT NULL, tool TEXT NOT NULL, payload TEXT NOT NULL,
          state TEXT NOT NULL DEFAULT 'pending', UNIQUE(event,user,opp,tool));
        CREATE TABLE IF NOT EXISTS applications(
          user TEXT REFERENCES users, opp TEXT REFERENCES opportunities, PRIMARY KEY(user,opp));
        CREATE TABLE IF NOT EXISTS outcomes(
          event TEXT, user TEXT REFERENCES users, opp TEXT REFERENCES opportunities,
          decision TEXT NOT NULL, PRIMARY KEY(event,user,opp));
        CREATE TABLE IF NOT EXISTS plan_steps(
          user TEXT REFERENCES users NOT NULL, opp TEXT REFERENCES opportunities NOT NULL,
          step_date TEXT NOT NULL, text TEXT NOT NULL,
          done INTEGER NOT NULL DEFAULT 0, fixed INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS outcome_reasons(
          event TEXT, user TEXT REFERENCES users, opp TEXT REFERENCES opportunities,
          reason TEXT NOT NULL, PRIMARY KEY(event,user,opp));
        """)
        for table, key in [("users", "user_id"), ("opportunities", "opportunity_id")]:
            rows = json.loads((ROOT / "data" / (table + ".json")).read_text(encoding="utf-8"))
            db.executemany(f"INSERT OR IGNORE INTO {table} VALUES (?,?)",
                           [(r[key], encode(r)) for r in rows])


def fetch(db, table, key):
    if table not in {"users", "opportunities"}:
        raise ValueError("Unknown table")
    row = db.execute(f"SELECT body FROM {table} WHERE id=?", (key,)).fetchone()
    if row is None:
        raise KeyError(key)
    return json.loads(row["body"])


def update_user_facts(user_id, changes):
    """Trusted profile editor / simulator. Apply before USER_PROFILE_UPDATED."""
    if not isinstance(changes, dict):
        raise ValueError("facts must be an object")
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        user = fetch(db, "users", user_id)
        user["facts"].update(changes)
        db.execute("UPDATE users SET body=? WHERE id=?", (encode(user), user_id))


PROFILE_FIELDS = ("goals", "skills", "certificates", "unavailable", "facts")


def _text_list(field, value):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f"{field} must be a list of nonempty text")
    return [v.strip() for v in value]


def _unavailable(value):
    """None은 '일정 미상'(check_schedule이 unknown으로 다룸). 목록이면 하루 단위 불가 구간."""
    if value is None:
        return None
    if not isinstance(value, list):
        raise ValueError("unavailable must be a list or None")
    blocks = []
    for block in value:
        if not isinstance(block, dict) or set(block) != {"start", "end", "reason"}:
            raise ValueError("unavailable items need exactly start, end, reason")
        start, end = _iso_day(block["start"]), _iso_day(block["end"])
        if start > end:
            raise ValueError(f"unavailable start after end: {start} > {end}")
        if not isinstance(block["reason"], str) or not block["reason"].strip():
            raise ValueError("unavailable reason must be nonempty text")
        blocks.append({"start": start, "end": end, "reason": block["reason"].strip()})
    return blocks


def update_user_profile(user_id, changes):
    """Trusted profile editor for the whole spec (Tool 아님). Like update_user_facts, the user edits it directly.
    goals/skills/certificates/unavailable are replaced; facts are merged and a None value removes that fact.
    Everything is validated first, so a bad field changes nothing. Returns the updated profile."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes must be a nonempty object")
    unknown = set(changes) - set(PROFILE_FIELDS)
    if unknown:
        raise ValueError(f"Unknown profile fields: {sorted(unknown)}")
    clean = {}
    for field in ("goals", "skills", "certificates"):
        if field in changes:
            clean[field] = _text_list(field, changes[field])
    if "unavailable" in changes:
        clean["unavailable"] = _unavailable(changes["unavailable"])
    if "facts" in changes and not isinstance(changes["facts"], dict):
        raise ValueError("facts must be an object")
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        user = fetch(db, "users", user_id)
        user.update(clean)
        for key, value in changes.get("facts", {}).items():
            if value is None:
                user["facts"].pop(key, None)
            else:
                user["facts"][key] = value
        db.execute("UPDATE users SET body=? WHERE id=?", (encode(user), user_id))
        return user


def record_outcome(event_id, user_id, opportunity_id, decision, reason=None):
    """C records one final decision, including an explicit recommendation dismissal.
    Optional reason (e.g. why the user declined) is kept in outcome_reasons, not in outcomes."""
    if decision not in {"act", "silent", "hold", "declined"}:
        raise ValueError("Unknown decision")
    if reason is not None and (not isinstance(reason, str) or not reason.strip()):
        raise ValueError("reason must be nonempty text")
    key = (event_id, user_id, opportunity_id)
    with connection() as db:
        db.execute("INSERT OR IGNORE INTO outcomes VALUES (?,?,?,?)", (*key, decision))
        saved = db.execute("SELECT decision FROM outcomes WHERE event=? AND user=? AND opp=?", key).fetchone()[0]
        if saved != decision:
            raise ValueError("Final outcome already recorded")
        if reason is not None:
            db.execute("INSERT OR IGNORE INTO outcome_reasons VALUES (?,?,?,?)", (*key, reason.strip()))
            saved = db.execute("SELECT reason FROM outcome_reasons WHERE event=? AND user=? AND opp=?",
                               key).fetchone()[0]
            if saved != reason.strip():
                raise ValueError("Outcome reason already recorded")


def propose(event_id, user_id, opportunity_id, tool, content=None):
    """Trusted interrupt handler freezes the exact displayed arguments per action."""
    if tool not in WRITES or not event_id:
        raise ValueError("Invalid proposal")
    if tool == "add_application":
        if content is not None:
            raise ValueError("add_application takes no content")
    elif not isinstance(content, str) or not content.strip():
        raise ValueError("Expected nonempty text")
    key = (event_id, user_id, opportunity_id, tool)
    payload = encode(content)
    with connection() as db:
        if tool == "reschedule_plan":
            _plan_moves(db, user_id, opportunity_id, content)  # 실행할 수 없는 일정 변경은 승인에 올리지 않는다.
        db.execute("INSERT OR IGNORE INTO requests(id,event,user,opp,tool,payload) VALUES (?,?,?,?,?,?)",
                   (uuid4().hex, *key, payload))
        row = db.execute("SELECT id,payload FROM requests WHERE event=? AND user=? AND opp=? AND tool=?", key).fetchone()
        if row["payload"] != payload:
            raise ValueError("Changed content needs a new review event")
        return row["id"]


def _iso_day(value):
    if not isinstance(value, str):
        raise ValueError(f"잘못된 날짜: {value!r}")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError(f"잘못된 날짜: {value}") from None


def parse_plan_steps(content):
    """체크리스트 Markdown에서 날짜 단계만 꺼낸다. [(date, text, done)], 날짜 줄이 없으면 []."""
    steps = []
    for line in (content or "").splitlines():
        m = PLAN_LINE.match(line)
        if m:
            steps.append((_iso_day(m.group(2)), m.group(3), m.group(1) != " "))
    return steps


def parse_moves(content):
    """'YYYY-MM-DD 할 일 -> YYYY-MM-DD' 줄 목록. 빈 줄은 무시하고, 형식이 다른 줄은 오류."""
    moves = []
    for line in (content or "").splitlines():
        if not line.strip():
            continue
        m = MOVE_LINE.match(line)
        if m is None:
            raise ValueError(f"일정 변경 형식이 아님: {line.strip()}")
        moves.append((_iso_day(m.group(1)), m.group(2), _iso_day(m.group(3))))
    if not moves:
        raise ValueError("옮길 단계가 없음")
    return moves


def replace_plan_steps(db, user_id, opportunity_id, content):
    """승인된 체크리스트 저장 시 tools가 같은 트랜잭션에서 부른다.
    날짜 단계가 있으면 이 사용자·공고의 단계를 새로 바꾸고, 가장 늦은 날짜(마지막 제출일)를 fixed=1로 둔다."""
    steps = parse_plan_steps(content)
    if not steps:
        return 0
    last = max(range(len(steps)), key=lambda i: (steps[i][0], i))
    db.execute("DELETE FROM plan_steps WHERE user=? AND opp=?", (user_id, opportunity_id))
    db.executemany("INSERT INTO plan_steps(user,opp,step_date,text,done,fixed) VALUES (?,?,?,?,?,?)",
                   [(user_id, opportunity_id, d, t, int(done), int(i == last))
                    for i, (d, t, done) in enumerate(steps)])
    return len(steps)


def plan_steps(db, user_id, opportunity_id):
    rows = db.execute("SELECT rowid AS step_id, step_date, text, done, fixed FROM plan_steps "
                      "WHERE user=? AND opp=? ORDER BY step_date, rowid", (user_id, opportunity_id))
    return [{"step_id": r["step_id"], "date": r["step_date"], "text": r["text"],
             "done": bool(r["done"]), "fixed": bool(r["fixed"])} for r in rows]


def _plan_moves(db, user_id, opportunity_id, content):
    """일정 변경을 검증만 한다(쓰기 없음). fixed 단계(마지막 제출일)는 못 옮기고,
    새 날짜는 제출일을 넘을 수 없다. 하나라도 틀리면 ValueError."""
    moves = parse_moves(content)
    steps = plan_steps(db, user_id, opportunity_id)
    if not steps:
        raise ValueError("저장된 준비 일정이 없음")
    submit = max((s["date"] for s in steps if s["fixed"]), default=None)
    planned = []
    for old, text, new in moves:
        hit = [s for s in steps if s["date"] == old and s["text"] == text]
        if not hit:
            raise ValueError(f"해당 단계 없음: {old} {text}")
        step = hit[0]
        if step["fixed"]:
            raise ValueError(f"제출일 단계는 옮길 수 없음: {old} {text}")
        if submit and new > submit:
            raise ValueError(f"제출일({submit}) 이후로 옮길 수 없음: {text} -> {new}")
        step["date"] = new
        planned.append({"step_id": step["step_id"], "text": text, "from": old, "to": new})
    return planned


def apply_moves(db, user_id, opportunity_id, content):
    """승인된 reschedule_plan 실행 시 tools가 같은 트랜잭션에서 부른다. 전부 검증한 뒤에만 바꾼다."""
    planned = _plan_moves(db, user_id, opportunity_id, content)
    db.executemany("UPDATE plan_steps SET step_date=? WHERE rowid=?", [(m["to"], m["step_id"]) for m in planned])
    return planned


def set_step_done(user_id, opportunity_id, step_id, done=True):
    """화면에서 사용자가 직접 완료 체크할 때 부르는 일반 함수(Tool 아님)."""
    if type(done) is not bool:
        raise ValueError("Expected explicit Boolean choice")
    with connection() as db:
        cur = db.execute("UPDATE plan_steps SET done=? WHERE rowid=? AND user=? AND opp=?",
                         (int(done), step_id, user_id, opportunity_id))
        if cur.rowcount == 0:
            raise KeyError(step_id)


def review(request_id, user_id, approved):
    """Called exclusively by the trusted UI on a human button click."""
    if type(approved) is not bool:
        raise ValueError("Expected explicit Boolean choice")
    choice = "approved" if approved else "rejected"
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT state FROM requests WHERE id=? AND user=?", (request_id, user_id)).fetchone()
        if row is None:
            raise KeyError(request_id)
        if row["state"] == "pending":
            db.execute("UPDATE requests SET state=? WHERE id=?", (choice, request_id))
        elif row["state"] != choice and not (approved and row["state"] == "done"):
            raise ValueError("Decision already finalized")


if __name__ == "__main__":
    init_db()
    print("SQLite 준비 완료")
