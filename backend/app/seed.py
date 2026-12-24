"""사용자, 공고, 데모 이벤트를 넣는다. 이미 있으면 건드리지 않는다. 실행: python -m app.seed"""

import json
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import runs
from app.db import SessionLocal
from app.models import Opportunity, Run, User

DATA = Path(__file__).resolve().parent.parent / "data"
# 처음 켰을 때 미리 도착해 있는 이벤트. 비용이 들지 않도록 키가 있어도 규칙 판단기로 처리한다.
FIRST_EVENTS = ("E01", "E02", "E03", "E04", "E05")


def load(name: str) -> list[dict]:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def catalog() -> list[dict]:
    """재생할 수 있는 이벤트. 채점용(E)과 시연용(D)을 일어난 순서로 돌려준다."""
    events = [{**e, "source": "scoring"} for e in load("events")] + [
        {**e, "source": "demo"} for e in load("demo_events")
    ]
    return sorted(events, key=lambda e: e["occurred_at"])


def receive(session: Session, event: dict, engine: str | None = None) -> tuple[Run, bool]:
    return runs.enqueue(
        session,
        event_id=event["event_id"],
        event_type=event["type"],
        user_id=event["user_id"],
        opportunity_id=event["opportunity_id"],
        occurred_at=event["occurred_at"],
        payload=event["payload"],
        engine=engine,
    )


def seed_people_and_postings(session: Session) -> None:
    known = set(session.scalars(select(User.id)))
    fields = ("name", "goals", "skills", "certificates", "projects", "unavailable", "watchlist", "facts", "fictional")
    session.add_all(
        User(id=u["user_id"], **{f: u[f] for f in fields}) for u in load("users") if u["user_id"] not in known
    )
    known = set(session.scalars(select(Opportunity.id)))
    session.add_all(
        Opportunity(id=o["opportunity_id"], body=o) for o in load("opportunities") if o["opportunity_id"] not in known
    )
    session.commit()


def seed(session: Session) -> None:
    fresh = session.scalar(select(User.id).limit(1)) is None
    seed_people_and_postings(session)
    if fresh:
        for event in load("events"):
            if event["event_id"] in FIRST_EVENTS:
                receive(session, event, engine="rules")


def wipe(session: Session) -> None:
    """데모를 처음으로. 실행 중이던 워커는 자기 실행이 사라진 것을 보고 멈춘다."""
    session.execute(
        text(
            "TRUNCATE users, opportunities, runs, approvals, run_steps, outcomes, applications, documents, plan_steps "
            "RESTART IDENTITY CASCADE"
        )
    )
    # 체크포인트 표는 워커가 처음 켜질 때 만든다.
    if session.scalar(text("SELECT to_regclass('langgraph.checkpoints')")):
        session.execute(text("TRUNCATE langgraph.checkpoints, langgraph.checkpoint_blobs, langgraph.checkpoint_writes"))
    session.commit()


if __name__ == "__main__":
    with SessionLocal() as s:
        seed(s)
