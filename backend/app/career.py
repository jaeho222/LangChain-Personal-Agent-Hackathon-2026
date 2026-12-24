"""사용자와 공고를 대조하는 규칙. 모델의 읽기 도구, 승인 전 검사, 화면의 네잎이 모두 이 함수를 쓴다.

여기에는 쓰기가 없다. 저장은 app/approvals.py에만 있다.
"""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Application, Approval, Opportunity, Outcome, PlanStep, Run, User

KST = timezone(timedelta(hours=9))


class Missing(KeyError):
    """없거나 이 사용자의 것이 아니다."""


class Invalid(ValueError):
    """사용자에게 그대로 보여줄 수 있는 입력 오류."""


def parse_time(value: str | datetime) -> datetime:
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    if moment.tzinfo is None:
        raise Invalid("시각에 시간대(+09:00)가 필요해요")
    return moment.astimezone(KST)


def user(session: Session, user_id: str) -> User:
    if row := session.get(User, user_id):
        return row
    raise Missing(f"없는 사용자: {user_id}")


def opportunity(session: Session, opportunity_id: str) -> dict:
    if row := session.get(Opportunity, opportunity_id):
        return row.body
    raise Missing(f"없는 공고: {opportunity_id}")


def profile(session: Session, user_id: str) -> dict:
    u = user(session, user_id)
    fields = ("name", "goals", "skills", "certificates", "projects", "unavailable", "watchlist", "facts", "career_plan")
    return {"user_id": u.id, **{f: getattr(u, f) for f in fields}}


def _cutoff(op: dict, now: datetime) -> tuple[str, str]:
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
        closed = now.replace(second=0, microsecond=0) > parse_time(value)
    return ("closed", "마감 경과") if closed else ("open", "마감 전")


def eligibility(session: Session, user_id: str, opportunity_id: str, as_of: str | datetime) -> dict:
    """공고에 적힌 자격과 마감을 이벤트 시각 기준으로 대조한다. 모르는 값은 통과도 탈락도 아니다."""
    facts = dict(user(session, user_id).facts)
    op = opportunity(session, opportunity_id)
    now = parse_time(as_of)
    if facts.get("graduation_date"):
        try:
            anniversary = now.date().replace(year=now.year + 1)
        except ValueError:  # 2월 29일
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
    last_day = date.fromisoformat(op["deadline"][:10]) if op["deadline"] else None
    return {
        "status": "ineligible" if failed else "unknown" if missing else "eligible",
        "passed": passed,
        "failed": failed,
        "needs_confirmation": missing,
        "deadline_status": deadline,
        "deadline": op["deadline"],
        "days_to_deadline": (last_day - now.date()).days if last_day else None,
        "as_of": now.isoformat(),
    }


def schedule(session: Session, user_id: str, opportunity_id: str) -> dict:
    """종일 불가 기간과 공고의 참여 기간을 대조한다. 일부만 겹치면 확정하지 않는다."""
    blocks = user(session, user_id).unavailable
    op = opportunity(session, opportunity_id)
    if blocks is None or not op["windows"]:
        return {"status": "unknown", "reasons": ["사용자 또는 공고 일정 미상"]}
    conflicts, uncertain = [], []
    for block in blocks:
        for window in op["windows"]:
            start, end = max(block["start"], window["start"]), min(block["end"], window["end"])
            if start <= end:
                covered = start == window["start"] and end == window["end"]
                certain = covered or op.get("calendar_precision") == "수업일 확정"
                (conflicts if certain else uncertain).append({"start": start, "end": end, "reason": block["reason"]})
    if conflicts:
        return {"status": "conflict", "reasons": conflicts}
    if uncertain or (op.get("partial_schedule") and blocks):
        return {"status": "unknown", "reasons": uncertain or ["전체 근무기간 확인 필요"]}
    return {"status": "clear", "reasons": ["등록한 전일 불가 일정과 충돌 없음"]}


def skill_gap(session: Session, user_id: str, opportunity_id: str) -> dict:
    """등록된 역량과 공고의 요구를 대조한다. 없다는 것은 '등록되지 않음'이지 '못 한다'가 아니다."""
    u = user(session, user_id)
    op = opportunity(session, opportunity_id)
    known = {s.strip().casefold() for s in u.skills + u.certificates}
    result: dict = {}
    for tier in ("required", "preferred"):
        skills = op[f"{tier}_skills"]
        result[f"{tier}_matched"] = [s for s in skills if s.strip().casefold() in known]
        result[f"{tier}_missing"] = [s for s in skills if s.strip().casefold() not in known]
    target = op.get("target_certificate")
    result["already_certified"] = bool(target and target.casefold() in known)
    return result


def history(session: Session, user_id: str, opportunity_id: str) -> dict:
    """이 공고에 대한 판단·승인 이력과, 다른 공고를 거절한 이유와 분야."""
    here = (Outcome.user_id == user_id, Outcome.opportunity_id == opportunity_id)
    outcomes = session.scalars(select(Outcome).where(*here).order_by(Outcome.id))
    reviews = session.execute(
        select(Run.event_id, Approval.tool, Approval.status)
        .join(Run, Run.id == Approval.run_id)
        .where(Approval.user_id == user_id, Approval.opportunity_id == opportunity_id, Approval.status != "blocked")
        .order_by(Approval.created_at)
    )
    declines = session.execute(
        select(Outcome, Opportunity.body)
        .join(Opportunity, Opportunity.id == Outcome.opportunity_id)
        .where(Outcome.user_id == user_id, Outcome.decision == "declined")
        .order_by(Outcome.id)
    ).all()
    elsewhere, by_goal = [], {}
    for row, body in declines:
        goal = body.get("goal")
        by_goal.setdefault(goal, set()).add(row.opportunity_id)
        if row.opportunity_id != opportunity_id:
            elsewhere.append(
                {"event": row.event_id, "opportunity_id": row.opportunity_id, "goal": goal, "reason": row.reason}
            )
    return {
        "in_application_list": session.get(Application, (user_id, opportunity_id)) is not None,
        "decisions": [{"event": o.event_id, "decision": o.decision} for o in outcomes],
        "reviews": [{"event": e, "tool": t, "state": s} for e, t, s in reviews],
        "declined_elsewhere": elsewhere,
        "declined_goal_counts": {g: len(opps) for g, opps in by_goal.items() if g is not None},
    }


def plan_rows(session: Session, user_id: str, opportunity_id: str) -> list[PlanStep]:
    return list(
        session.scalars(
            select(PlanStep)
            .where(PlanStep.user_id == user_id, PlanStep.opportunity_id == opportunity_id)
            .order_by(PlanStep.step_date, PlanStep.id)
        )
    )


def plan_progress(session: Session, user_id: str, opportunity_id: str, as_of: str | datetime) -> dict:
    today = parse_time(as_of).date()
    user(session, user_id)
    opportunity(session, opportunity_id)
    steps = [
        {
            "step_id": s.id,
            "date": s.step_date.isoformat(),
            "text": s.text,
            "done": s.done,
            "fixed": s.fixed,
            "overdue": not s.done and s.step_date < today,
        }
        for s in plan_rows(session, user_id, opportunity_id)
    ]
    return {
        "steps": steps,
        "overdue": [s for s in steps if s["overdue"]],
        "completed": sum(s["done"] for s in steps),
        "total": len(steps),
        "submission_date": max((s["date"] for s in steps if s["fixed"]), default=None),
        "as_of": parse_time(as_of).isoformat(),
    }


def four_checks(session: Session, user_id: str, opportunity_id: str, as_of: str | datetime) -> list[dict]:
    """네잎: 목표, 자격, 일정, 역량. status는 yes / no / unknown."""
    u, op = user(session, user_id), opportunity(session, opportunity_id)
    fit = op["goal"] in u.goals
    can = eligibility(session, user_id, opportunity_id, as_of)
    when = schedule(session, user_id, opportunity_id)
    gap = skill_gap(session, user_id, opportunity_id)

    if when["status"] == "conflict":
        when_note = f"{when['reasons'][0]['reason']}과 겹쳐요"
    else:
        when_note = "겹치는 일정이 없어요" if when["status"] == "clear" else "참여 기간을 확인해야 해요"
    if gap["already_certified"]:
        skill, skill_note = "no", f"{op['target_certificate']}를 이미 갖고 있어요"
    elif gap["required_missing"]:
        skill, skill_note = "unknown", f"{', '.join(gap['required_missing'])} 경험이 등록되지 않았어요"
    else:
        skill = "yes"
        skill_note = "필수 역량을 모두 갖고 있어요" if gap["required_matched"] else "필수 역량 조건이 없어요"
    can_note = {
        "eligible": "지원 자격을 채웠어요",
        "ineligible": f"맞지 않는 조건: {', '.join(can['failed'])}",
        "unknown": f"확인할 조건: {', '.join(can['needs_confirmation'])}",
    }[can["status"]]
    return [
        {
            "key": "goal",
            "label": "목표",
            "status": "yes" if fit else "no",
            "note": f"{op['goal']} 분야는 희망 분야{'예요' if fit else '가 아니에요'}",
        },
        {
            "key": "eligibility",
            "label": "자격",
            "status": {"eligible": "yes", "ineligible": "no", "unknown": "unknown"}[can["status"]],
            "note": can_note,
        },
        {
            "key": "schedule",
            "label": "일정",
            "status": {"clear": "yes", "conflict": "no", "unknown": "unknown"}[when["status"]],
            "note": when_note,
        },
        {"key": "skills", "label": "역량", "status": skill, "note": skill_note},
    ]


# ---- 사용자가 직접 고치는 것 (모델 도구가 아니다) ----

PROFILE_FIELDS = ("goals", "skills", "certificates", "unavailable", "facts")


def _iso_day(value) -> str:
    if not isinstance(value, str):
        raise Invalid(f"잘못된 날짜: {value!r}")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise Invalid(f"잘못된 날짜: {value}") from None


def _text_list(field: str, value) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise Invalid(f"{field}에는 빈칸이 아닌 글자 목록이 필요해요")
    return list(dict.fromkeys(v.strip() for v in value))


def _unavailable(value) -> list[dict] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise Invalid("불가 기간은 목록이어야 해요")
    blocks = []
    for block in value:
        if not isinstance(block, dict) or set(block) != {"start", "end", "reason"}:
            raise Invalid("불가 기간에는 시작일, 종료일, 이유가 모두 필요해요")
        start, end = _iso_day(block["start"]), _iso_day(block["end"])
        if start > end:
            raise Invalid(f"시작일이 종료일보다 늦어요: {start} ~ {end}")
        if not isinstance(block["reason"], str) or not block["reason"].strip():
            raise Invalid("불가 기간의 이유를 적어 주세요")
        blocks.append({"start": start, "end": end, "reason": block["reason"].strip()})
    return blocks


def update_profile(session: Session, user_id: str, changes: dict) -> User:
    """목록은 통째로 바꾸고 facts는 합친다(None이면 지움). 하나라도 틀리면 아무것도 바꾸지 않는다."""
    if not isinstance(changes, dict) or not changes:
        raise Invalid("바꿀 내용이 없어요")
    if unknown := set(changes) - set(PROFILE_FIELDS):
        raise Invalid(f"고칠 수 없는 항목이에요: {sorted(unknown)}")
    clean = {f: _text_list(f, changes[f]) for f in ("goals", "skills", "certificates") if f in changes}
    if "unavailable" in changes:
        clean["unavailable"] = _unavailable(changes["unavailable"])
    facts = changes.get("facts", {})
    if not isinstance(facts, dict):
        raise Invalid("기본 정보의 형식이 맞지 않아요")
    if facts.get("graduation_date"):
        facts = {**facts, "graduation_date": _iso_day(facts["graduation_date"])}

    row = session.get(User, user_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise Missing(user_id)
    for field, value in clean.items():
        setattr(row, field, value)
    row.facts = {k: v for k, v in {**row.facts, **facts}.items() if v is not None}
    session.flush()
    return row


def record_outcome(
    session: Session, event_id: str, user_id: str, opportunity_id: str, decision: str, reason: str | None = None
) -> None:
    """같은 판단을 다시 기록하면 그대로 두고, 다른 값으로 덮어쓰려 하면 거부한다."""
    if decision not in {"act", "silent", "hold", "declined"}:
        raise Invalid("알 수 없는 판단이에요")
    if reason is not None and (not isinstance(reason, str) or not reason.strip()):
        raise Invalid("이유는 빈칸일 수 없어요")
    kind = "reply" if decision == "declined" else "judgement"
    saved = session.get(Outcome, (event_id, user_id, opportunity_id, kind))
    if saved is None:
        session.add(
            Outcome(
                event_id=event_id,
                user_id=user_id,
                opportunity_id=opportunity_id,
                kind=kind,
                decision=decision,
                reason=reason.strip() if reason else None,
            )
        )
        session.flush()
    elif saved.decision != decision or (reason is not None and saved.reason != reason.strip()):
        raise Invalid("이미 다른 답이 기록돼 있어요")


def set_step_done(session: Session, user_id: str, step_id: int, done: bool) -> PlanStep:
    if type(done) is not bool:
        raise Invalid("완료 여부는 참/거짓이어야 해요")
    row = session.get(PlanStep, step_id)
    if row is None or row.user_id != user_id:
        raise Missing(step_id)
    row.done = done
    session.flush()
    return row
