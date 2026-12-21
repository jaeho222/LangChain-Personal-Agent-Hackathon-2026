"""SQLite storage and trusted UI entry points. Only tools.TOOLS go to the model."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
WRITES = {"create_application_plan", "save_application_draft", "add_application", "update_career_plan"}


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


def record_outcome(event_id, user_id, opportunity_id, decision):
    """C records one final decision, including an explicit recommendation dismissal."""
    if decision not in {"act", "silent", "hold", "declined"}:
        raise ValueError("Unknown decision")
    key = (event_id, user_id, opportunity_id)
    with connection() as db:
        db.execute("INSERT OR IGNORE INTO outcomes VALUES (?,?,?,?)", (*key, decision))
        saved = db.execute("SELECT decision FROM outcomes WHERE event=? AND user=? AND opp=?", key).fetchone()[0]
        if saved != decision:
            raise ValueError("Final outcome already recorded")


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
        db.execute("INSERT OR IGNORE INTO requests(id,event,user,opp,tool,payload) VALUES (?,?,?,?,?,?)",
                   (uuid4().hex, *key, payload))
        row = db.execute("SELECT id,payload FROM requests WHERE event=? AND user=? AND opp=? AND tool=?", key).fetchone()
        if row["payload"] != payload:
            raise ValueError("Changed content needs a new review event")
        return row["id"]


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
