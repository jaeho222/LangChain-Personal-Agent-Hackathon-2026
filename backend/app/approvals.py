"""승인과 저장. 업무 데이터를 바꾸는 코드는 이 파일의 execute() 하나뿐이다.

에이전트가 쓰기 도구를 불러도 여기서 승인된 줄을 찾지 못하면 PermissionError로 끝난다.
프롬프트나 LangGraph 설정이 잘못돼도 이 검사는 남는다.
"""

import re
import uuid
from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import career
from app.models import WRITE_TOOLS, Application, Approval, Document, Opportunity, PlanStep, Run, User

# "- [ ] 2026-11-25 성적표 발급" (완료 표시 [x]도 허용)
PLAN_LINE = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s*(\d{4}-\d{2}-\d{2})\s+(.+?)\s*$")
# "2026-11-25 성적표 발급 -> 2026-11-26"
MOVE_LINE = re.compile(r"^\s*(?:[-*]\s*)?(\d{4}-\d{2}-\d{2})\s+(.+?)\s*->\s*(\d{4}-\d{2}-\d{2})\s*$")
MAX_CONTENT = 8000
# 지원을 전제로 하는 쓰기. 자격이 없거나 일정이 겹치면 사용자에게 묻지도 않는다.
NEEDS_FIT = {"save_application_draft", "create_application_plan", "add_application"}


class AlreadyDecided(Exception):
    """이미 다른 답으로 끝난 승인 요청이다."""


# ---- 내용 읽기 ----


def parse_plan(content: str | None) -> list[tuple[date, str, bool]]:
    steps = []
    for line in (content or "").splitlines():
        if m := PLAN_LINE.match(line):
            steps.append((date.fromisoformat(career._iso_day(m[2])), m[3], m[1] != " "))
    return steps


def parse_moves(content: str | None) -> list[tuple[date, str, date]]:
    moves = []
    for line in filter(str.strip, (content or "").splitlines()):
        m = MOVE_LINE.match(line)
        if m is None:
            raise career.Invalid(f"일정 변경 형식이 아니에요: {line.strip()}")
        moves.append((date.fromisoformat(career._iso_day(m[1])), m[2], date.fromisoformat(career._iso_day(m[3]))))
    if not moves:
        raise career.Invalid("옮길 단계가 없어요")
    return moves


def plan_moves(session: Session, user_id: str, opportunity_id: str, content: str | None) -> list[tuple[PlanStep, date]]:
    """일정 변경을 검증만 한다. 하나라도 틀리면 전부 거부한다."""
    moves = parse_moves(content)
    steps = career.plan_rows(session, user_id, opportunity_id)
    if not steps:
        raise career.Invalid("저장된 준비 일정이 없어요")
    submit = max((s.step_date for s in steps if s.fixed), default=None)
    left, planned = list(steps), []
    for old, text, new in moves:
        step = next((s for s in left if s.step_date == old and s.text == text), None)
        if step is None:
            raise career.Invalid(f"해당 단계가 없어요: {old} {text}")
        if step.fixed:
            raise career.Invalid(f"제출일은 옮길 수 없어요: {old} {text}")
        if submit and new > submit:
            raise career.Invalid(f"제출일({submit}) 뒤로는 옮길 수 없어요: {text} -> {new}")
        left.remove(step)
        planned.append((step, new))
    return planned


def validate(session: Session, tool: str, user_id: str, opportunity_id: str, content: str | None) -> None:
    """실행할 수 없는 제안은 승인 화면에 올리지 않는다."""
    if tool not in WRITE_TOOLS:
        raise career.Invalid(f"알 수 없는 작업이에요: {tool}")
    if tool == "add_application":
        if content is not None:
            raise career.Invalid("지원 목록 추가에는 내용이 필요 없어요")
        return
    if not isinstance(content, str) or not content.strip():
        raise career.Invalid("내용이 비어 있어요")
    if len(content) > MAX_CONTENT:
        raise career.Invalid(f"내용이 너무 길어요. {MAX_CONTENT:,}자까지 저장할 수 있어요")
    if tool == "reschedule_plan":
        plan_moves(session, user_id, opportunity_id, content)
    if tool == "create_application_plan":
        deadline = career.opportunity(session, opportunity_id)["deadline"]
        late = [t for d, t, _ in parse_plan(content) if deadline and d.isoformat() > deadline[:10]]
        if late:
            raise career.Invalid(f"공고 마감({deadline[:10]})보다 늦은 단계가 있어요: {late[0]}")


# ---- 제안 → 승인 ----


def screen(session: Session, run: Run, tool: str, args: dict) -> str | None:
    """사용자에게 물어봐도 되는 제안인지 코드로 검사한다. 막아야 하면 이유를 돌려준다."""
    if args.get("user_id") != run.user_id or args.get("opportunity_id") != run.opportunity_id:
        return "이 이벤트의 사용자와 공고가 아닌 곳에는 쓸 수 없어요"
    asked = select(func.count()).where(Approval.run_id == run.id, Approval.status != "blocked")
    if session.scalar(asked):
        return "한 이벤트에서는 한 번만 물어볼 수 있어요"
    if tool in NEEDS_FIT:
        can = career.eligibility(session, run.user_id, run.opportunity_id, run.occurred_at)
        if can["status"] == "ineligible":
            return f"지원할 수 없는 공고예요: {', '.join(can['failed'])}"
        if career.schedule(session, run.user_id, run.opportunity_id)["status"] == "conflict":
            return "참여할 수 없는 기간과 겹치는 공고예요"
    try:
        validate(session, tool, run.user_id, run.opportunity_id, args.get("content"))
    except career.Invalid as error:
        return str(error)
    return None


def propose(session: Session, run: Run, tool_call_id: str, tool: str, args: dict) -> Approval:
    """화면에 보일 인자를 그대로 고정한다. 같은 도구 호출로 두 번 불러도 승인 요청은 하나다."""
    same = select(Approval).where(Approval.run_id == run.id, Approval.tool_call_id == tool_call_id)
    if found := session.scalar(same):
        return found
    blocked = screen(session, run, tool, args)
    content = args.get("content")
    row = Approval(
        run_id=run.id,
        tool_call_id=tool_call_id,
        user_id=run.user_id,
        opportunity_id=run.opportunity_id,
        tool=tool,
        proposed=content if content is None else str(content)[:MAX_CONTENT],
        content=content if content is None else str(content)[:MAX_CONTENT],
        status="blocked" if blocked else "pending",
        reason=blocked or "",
    )
    session.add(row)
    session.flush()
    return row


def decide(
    session: Session, approval_id: uuid.UUID, user_id: str, action: str, content: str | None = None, reason: str = ""
) -> tuple[Approval, bool]:
    """(승인 요청, 이번에 새로 정해졌는지). 같은 답을 두 번 보내면 처음 결과를 돌려주고 다시 실행하지 않는다."""
    row = session.scalar(
        select(Approval).where(Approval.id == approval_id, Approval.user_id == user_id).with_for_update()
    )
    if row is None or row.status == "blocked":
        raise career.Missing(approval_id)
    if action not in {"approve", "edit", "reject"}:
        raise career.Invalid("승인, 수정, 거절 중 하나를 골라 주세요")
    accepted = action != "reject"
    final = content if action == "edit" else row.proposed
    if row.status != "pending":
        same = (row.status in {"approved", "done"}) == accepted and (not accepted or final == row.content)
        if not same:
            raise AlreadyDecided
        return row, False
    if accepted:
        validate(session, row.tool, row.user_id, row.opportunity_id, final)
        row.content = final
    row.status = "approved" if accepted else "rejected"
    row.reason = reason.strip()
    row.decided_at = func.now()
    session.flush()
    return row, True


# ---- 승인된 일 실행 ----


def execute(
    session: Session,
    *,
    run_id: uuid.UUID,
    tool_call_id: str,
    tool: str,
    user_id: str,
    opportunity_id: str,
    content: str | None = None,
) -> dict:
    """승인된 바로 그 호출만 저장한다. 저장과 '실행함' 표시가 한 트랜잭션이라 다시 불러도 한 번만 반영된다."""
    row = session.scalar(
        select(Approval)
        .where(
            Approval.run_id == run_id,
            Approval.tool_call_id == tool_call_id,
            Approval.tool == tool,
            Approval.user_id == user_id,
            Approval.opportunity_id == opportunity_id,
        )
        .with_for_update()
    )
    if row is None or row.status not in {"approved", "done"} or row.content != content:
        raise PermissionError("이 사용자·공고·내용에 대한 승인이 필요해요")
    if row.status == "done":
        return row.result
    result = {"status": "saved", "approval_id": str(row.id), "tool": tool, **_save(session, row)}
    row.status, row.result, row.executed_at = "done", result, func.now()
    session.flush()
    return result


def _save(session: Session, row: Approval) -> dict:
    owner = {"user_id": row.user_id, "opportunity_id": row.opportunity_id}
    if row.tool == "add_application":
        session.execute(insert(Application).values(**owner, approval_id=row.id).on_conflict_do_nothing())
        return {}
    if row.tool == "update_career_plan":
        user = session.get(User, row.user_id, with_for_update=True)
        user.career_plan, user.career_plan_approval_id = row.content, row.id
        return {}
    if row.tool == "reschedule_plan":
        moves = plan_moves(session, row.user_id, row.opportunity_id, row.content)
        for step, new in moves:
            step.step_date, step.approval_id = new, row.id
        return {"moved": len(moves)}
    if row.tool == "create_application_plan":
        if steps := parse_plan(row.content):
            last = max(range(len(steps)), key=lambda i: (steps[i][0], i))
            session.execute(delete(PlanStep).filter_by(**owner))
            session.add_all(
                PlanStep(**owner, approval_id=row.id, step_date=d, text=t, done=done, fixed=i == last)
                for i, (d, t, done) in enumerate(steps)
            )
    kind = "checklist" if row.tool == "create_application_plan" else "draft"
    document = Document(**owner, approval_id=row.id, kind=kind, content=row.content)
    session.add(document)
    session.flush()
    return {"document_id": str(document.id)}


# ---- 승인하면 무엇이 바뀌는지 ----


def preview(session: Session, tool: str, user_id: str, opportunity_id: str, content: str | None) -> dict:
    """지금 저장된 것과 승인 뒤의 차이. 고치는 중에도 같은 함수로 다시 계산한다."""
    out: dict = {"summary": "", "rows": [], "warnings": [], "error": None}
    try:
        validate(session, tool, user_id, opportunity_id, content)
    except career.Invalid as error:
        out["error"] = str(error)
        return out

    def line(kind: str, label: str, before: str | None = None, after: str | None = None) -> None:
        out["rows"].append({"kind": kind, "label": label, "before": before, "after": after})

    title = career.opportunity(session, opportunity_id)["title"]
    if tool == "add_application":
        listed = session.get(Application, (user_id, opportunity_id)) is not None
        line("keep" if listed else "add", title, None, "지원 목록")
        out["summary"] = "이미 지원 목록에 있어요" if listed else "지원 목록에 공고 1개를 넣어요"
    elif tool == "reschedule_plan":
        moving = {s.id: new for s, new in plan_moves(session, user_id, opportunity_id, content)}
        for s in career.plan_rows(session, user_id, opportunity_id):
            new = moving.get(s.id)
            line(
                "move" if new and new != s.step_date else "keep",
                s.text,
                s.step_date.isoformat(),
                (new or s.step_date).isoformat(),
            )
        out["summary"] = f"준비 일정 {len(moving)}개의 날짜를 옮겨요. 제출일은 그대로예요"
    elif tool == "create_application_plan":
        old = {(s.step_date, s.text) for s in career.plan_rows(session, user_id, opportunity_id)}
        steps = parse_plan(content)
        new = {(d, t) for d, t, _ in steps}
        if steps:
            for d, t in sorted(old - new):
                line("remove", t, d.isoformat(), None)
            for d, t, _ in sorted(steps):
                line("keep" if (d, t) in old else "add", t, d.isoformat() if (d, t) in old else None, d.isoformat())
            out["summary"] = f"캘린더에 준비 일정 {len(new - old)}개를 넣어요"
            if old - new:
                out["summary"] += f". 전에 저장한 {len(old - new)}개는 빠져요"
        else:
            line("add", "체크리스트 문서", None, f"{len(content):,}자")
            out["summary"] = "체크리스트를 문서로 저장해요"
            out["warnings"].append("날짜가 적힌 할 일이 없어서 캘린더에는 들어가지 않아요")
    elif tool == "update_career_plan":
        before = career.user(session, user_id).career_plan
        line("replace" if before else "add", "취업 준비 계획", before, content)
        out["summary"] = "지금 계획을 새 계획으로 바꿔요" if before else "프로필에 취업 준비 계획을 새로 넣어요"
    else:
        count = session.scalar(
            select(func.count()).where(
                Document.user_id == user_id, Document.opportunity_id == opportunity_id, Document.kind == "draft"
            )
        )
        line("add", "자기소개서 초안", f"{count}개 있음" if count else None, f"{len(content):,}자")
        out["summary"] = "내 문서에 자기소개서 초안 1개를 저장해요"
        if blanks := len(re.findall(r"\[[^\]\n]{3,}\]", content)):
            out["warnings"].append(f"직접 채울 빈칸이 {blanks}개 남아 있어요")
        if extra := unsupported_terms(session, user_id, opportunity_id, content):
            out["warnings"].append(f"프로필에 없는 역량이 적혀 있어요: {', '.join(extra)}. 사실인지 확인해 주세요")
    return out


def unsupported_terms(session: Session, user_id: str, opportunity_id: str, content: str) -> list[str]:
    """초안에 나오지만 프로필에는 없는 역량 이름. 공고들이 쓰는 역량 이름만 찾으므로 전부 잡지는 못한다."""
    u, op = career.user(session, user_id), career.opportunity(session, opportunity_id)
    vocabulary = {
        s
        for body in session.scalars(select(Opportunity.body))
        for s in body["required_skills"] + body["preferred_skills"]
    }
    own = " ".join(u.skills + u.certificates + u.projects + u.goals).casefold()
    text = content.replace(op["title"], "").replace(op["organization"], "").casefold()

    def mentioned(term: str) -> bool:
        # 'SQL'이 'SQLD' 안에서 걸리지 않게 영문·숫자 경계를 본다.
        return re.search(rf"(?<![a-z0-9]){re.escape(term.casefold())}(?![a-z0-9])", text) is not None

    return sorted(s for s in vocabulary if s.casefold() not in own and mentioned(s))
