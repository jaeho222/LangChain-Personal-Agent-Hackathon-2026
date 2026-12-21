"""Seven reads and five write tools. Set CAREER_DB / CAREER_OUTPUT_DIR to isolate runs."""
from __future__ import annotations

import json
import os
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import database as store

KST = timezone(timedelta(hours=9))
active_request = ContextVar("active_request", default=None)


@contextmanager
def approved_call(request_id):
    """Trusted adapter binds the reviewed request to this one resumed tool invocation."""
    token = active_request.set(request_id)
    try:
        yield
    finally:
        active_request.reset(token)


def get_user_profile(user_id: str) -> dict:
    """Return profile, goals, projects, verified skill tags and unavailable dates."""
    with store.connection() as db:
        return store.fetch(db, "users", user_id)


def get_opportunity(opportunity_id: str) -> dict:
    """Return a source-linked opportunity and its selected eligibility facts."""
    with store.connection() as db:
        return store.fetch(db, "opportunities", opportunity_id)


def _reference(value):
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("as_of requires a UTC offset")
    return moment.astimezone(KST)


def _cutoff(op, now):
    value = op["deadline"]
    if op.get("availability") == "paused":
        return "closed", "모집 일시 중단"
    if value is None:
        return ("rolling", "상시 모집") if op.get("availability") == "rolling" else ("unknown", "마감 미상")
    if "T" not in value:
        day = date.fromisoformat(value)
        if day == now.date():
            return "unknown", "마감 당일 시각 미공개"
        closed = now.date() > day
    else:
        closed = now.replace(second=0, microsecond=0) > _reference(value)
    return ("closed", "마감 경과") if closed else ("open", "마감 전")


def check_eligibility(user_id: str, opportunity_id: str, as_of: str) -> dict:
    """Check explicit hard rules at the offset-aware event time. Skill evidence is separate."""
    user = get_user_profile(user_id)
    op = get_opportunity(opportunity_id)
    now = _reference(as_of)
    facts = user["facts"].copy()
    if facts.get("graduation_date"):
        try:
            anniversary = now.date().replace(year=now.year + 1)
        except ValueError:  # Leap day
            anniversary = date(now.year + 1, 2, 28)
        facts["year_to_graduation"] = date.fromisoformat(facts["graduation_date"]) >= anniversary
    deadline, note = _cutoff(op, now)
    failed = [note] if deadline == "closed" else []
    missing = ([note] if deadline == "unknown" else []) + list(op.get("manual_checks", []))
    passed = []
    for rule in op["rules"]:
        value = facts.get(rule["field"])
        if value is None:
            missing.append(rule["label"])
        elif any(type(value) is type(v) and value == v for v in rule["allowed"]):
            passed.append(rule["label"])
        else:
            failed.append(rule["label"])
    deadline_date = date.fromisoformat(op["deadline"][:10]) if op["deadline"] else None
    remaining_days = (deadline_date - now.date()).days if deadline_date else None
    return {"status": "ineligible" if failed else "unknown" if missing else "eligible",
            "passed": passed, "failed": failed, "needs_confirmation": missing,
            "deadline_status": deadline, "deadline": op["deadline"], "days_to_deadline": remaining_days, "as_of": as_of}


def check_schedule(user_id: str, opportunity_id: str) -> dict:
    """Compare inclusive, full-day unavailable blocks with stated participation periods."""
    user = get_user_profile(user_id)
    op = get_opportunity(opportunity_id)
    blocks = user.get("unavailable")
    windows = op["windows"]
    if blocks is None or not windows:
        return {"status": "unknown", "reasons": ["사용자 또는 공고 일정 미상"]}
    conflicts, uncertain = [], []
    for block in blocks:
        for window in windows:
            start = max(block["start"], window["start"])
            end = min(block["end"], window["end"])
            if start <= end:
                # A partial overlap with a course period need not be a class-day conflict.
                covered = start == window["start"] and end == window["end"]
                certain = covered or op.get("calendar_precision") == "수업일 확정"
                (conflicts if certain else uncertain).append(
                    {"start": start, "end": end, "reason": block["reason"]})
    if conflicts:
        return {"status": "conflict", "reasons": conflicts}
    if uncertain or (op.get("partial_schedule") and blocks):
        return {"status": "unknown", "reasons": uncertain or ["전체 근무기간 확인 필요"]}
    return {"status": "clear", "reasons": ["등록한 전일 불가 일정과 충돌 없음"]}


def analyze_skill_gap(user_id: str, opportunity_id: str) -> dict:
    """Compare tags separately by priority. Missing tags are unverified, not proof of inability."""
    user = get_user_profile(user_id)
    op = get_opportunity(opportunity_id)
    known = {s.strip().casefold() for s in user["skills"] + user["certificates"]}
    result = {}
    for tier in ("required", "preferred"):
        skills = op[tier + "_skills"]
        result[tier + "_matched"] = [s for s in skills if s.strip().casefold() in known]
        result[tier + "_missing"] = [s for s in skills if s.strip().casefold() not in known]
    result["already_certified"] = bool(op.get("target_certificate") and
                                       op["target_certificate"].casefold() in known)
    return result


def get_application_history(user_id: str, opportunity_id: str) -> dict:
    """Return this user's decisions, application status, and review history for this posting,
    plus the user's declines of other postings with their reason and field (goal),
    and how many distinct postings the user declined per field."""
    key = (user_id, opportunity_id)
    with store.connection() as db:
        outcomes = db.execute("SELECT event,decision FROM outcomes WHERE user=? AND opp=? ORDER BY rowid", key)
        reviews = db.execute("SELECT event,tool,state FROM requests WHERE user=? AND opp=? ORDER BY rowid", key)
        applied = db.execute("SELECT 1 FROM applications WHERE user=? AND opp=?", key).fetchone()
        result = {"in_application_list": applied is not None, "decisions": [dict(r) for r in outcomes],
                  "reviews": [dict(r) for r in reviews]}
        declines = db.execute(
            "SELECT o.event, o.opp, r.reason, p.body FROM outcomes o "
            "JOIN opportunities p ON p.id = o.opp "
            "LEFT JOIN outcome_reasons r ON r.event = o.event AND r.user = o.user AND r.opp = o.opp "
            "WHERE o.user=? AND o.decision='declined' ORDER BY o.rowid", (user_id,)).fetchall()
    elsewhere, by_goal = [], {}
    for row in declines:
        goal = json.loads(row["body"]).get("goal")
        by_goal.setdefault(goal, set()).add(row["opp"])
        if row["opp"] != opportunity_id:
            elsewhere.append({"event": row["event"], "opportunity_id": row["opp"], "goal": goal,
                              "reason": row["reason"]})
    result["declined_elsewhere"] = elsewhere
    result["declined_goal_counts"] = {g: len(opps) for g, opps in by_goal.items() if g is not None}
    return result


def _export(tool, request_id, content):
    directory = "application_plans" if tool == "create_application_plan" else "drafts"
    root = Path(os.getenv("CAREER_OUTPUT_DIR", store.ROOT / "outputs")) / directory
    root.mkdir(parents=True, exist_ok=True)
    path = root / (request_id + ".md")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(content)
            file.flush()
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return str(path)


def _save(tool, user_id, opportunity_id, content=None):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM requests WHERE id=? AND user=? AND opp=? AND tool=?",
                         (active_request.get(), user_id, opportunity_id, tool)).fetchone()
        if row is None or row["state"] not in {"approved", "done"} or row["payload"] != store.encode(content):
            raise PermissionError("이 사용자·공고·내용에 대한 승인이 필요합니다.")
        if row["state"] == "approved":
            if tool == "add_application":
                db.execute("INSERT OR IGNORE INTO applications VALUES (?,?)", (user_id, opportunity_id))
            elif tool == "update_career_plan":
                user = store.fetch(db, "users", user_id)
                user["career_plan"] = content
                db.execute("UPDATE users SET body=? WHERE id=?", (store.encode(user), user_id))
            elif tool == "create_application_plan":
                store.replace_plan_steps(db, user_id, opportunity_id, content)
            elif tool == "reschedule_plan":
                store.apply_moves(db, user_id, opportunity_id, content)
            db.execute("UPDATE requests SET state='done' WHERE id=?", (row["id"],))
    # DB is canonical. A retry recreates a failed/missing export from the immutable payload.
    result = {"status": "saved", "request_id": row["id"], "tool": tool}
    if tool in {"create_application_plan", "save_application_draft"}:
        result["file"] = _export(tool, row["id"], json.loads(row["payload"]))
    return result


def create_application_plan(user_id: str, opportunity_id: str, content: str) -> dict:
    """Save the reviewed application checklist as Markdown."""
    return _save("create_application_plan", user_id, opportunity_id, content)


def save_application_draft(user_id: str, opportunity_id: str, content: str) -> dict:
    """Save the reviewed cover-letter draft as Markdown."""
    return _save("save_application_draft", user_id, opportunity_id, content)


def add_application(user_id: str, opportunity_id: str) -> dict:
    """Add an approved opportunity to the user's internal application list."""
    return _save("add_application", user_id, opportunity_id)


def update_career_plan(user_id: str, opportunity_id: str, content: str) -> dict:
    """Save the reviewed career plan in the user profile."""
    return _save("update_career_plan", user_id, opportunity_id, content)


def get_plan_progress(user_id: str, opportunity_id: str, as_of: str) -> dict:
    """Return dated preparation steps, which are done, and which are overdue at the offset-aware as_of.
    The step marked fixed is the final submission date and cannot be rescheduled."""
    today = _reference(as_of).date().isoformat()
    with store.connection() as db:
        store.fetch(db, "users", user_id)
        store.fetch(db, "opportunities", opportunity_id)
        steps = store.plan_steps(db, user_id, opportunity_id)
    for step in steps:
        step["overdue"] = not step["done"] and step["date"] < today
    submit = max((s["date"] for s in steps if s["fixed"]), default=None)
    return {"steps": steps, "overdue": [s for s in steps if s["overdue"]],
            "completed": sum(s["done"] for s in steps), "total": len(steps),
            "submission_date": submit, "as_of": as_of}


def reschedule_plan(user_id: str, opportunity_id: str, content: str) -> dict:
    """Move reviewed steps. content lines: 'YYYY-MM-DD 할 일 -> YYYY-MM-DD'.
    The fixed submission step cannot move and no step may move past it."""
    return _save("reschedule_plan", user_id, opportunity_id, content)


TOOLS = [get_user_profile, get_opportunity, check_eligibility, check_schedule,
         analyze_skill_gap, get_application_history, create_application_plan,
         save_application_draft, add_application, update_career_plan,
         get_plan_progress, reschedule_plan]
