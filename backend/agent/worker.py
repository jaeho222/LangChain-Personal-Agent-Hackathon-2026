"""에이전트 워커. 실행: python -m agent.worker

판단과 실행은 여기서만 일어난다. API는 이벤트와 사용자의 답을 표에 적어 둘 뿐이다.
"""

import os
import signal
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import structlog
from langgraph.types import Command
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from agent import decision, graph
from agent.model import build_model, default_engine
from agent.prompts import REPAIR
from agent.tools import Scope
from agent.trace import BudgetExceeded, text_of
from app import approvals, career, runs
from app.config import Settings, get_settings
from app.db import SessionLocal
from app.models import WRITE_TOOLS, Approval, Run, RunStep, WorkerStatus

log = structlog.get_logger()
MAX_ROUNDS = 6


class UnreadableAnswer(RuntimeError):
    """두 번 물어도 모델이 결과 형식을 지키지 않았다."""


class Worker:
    def __init__(
        self,
        checkpointer,
        settings: Settings | None = None,
        session_factory: Callable[[], Session] = SessionLocal,
        model_factory=build_model,
    ):
        self.checkpointer = checkpointer
        self.settings = settings or get_settings()
        self.session_factory = session_factory
        self.model_factory = model_factory

    # ---- 큐 ----

    def work_once(self) -> bool:
        s = self.settings
        with self.session_factory() as session:
            run = runs.claim_next(session, lease_seconds=s.lease_seconds, max_failures=s.max_failures)
        if run is None:
            return False
        self.process(run)
        return True

    def process(self, run: Run) -> None:
        bound = log.bind(run_id=str(run.id), event_id=run.event_id, attempt=run.attempts)
        try:
            run = self._prepare(run)
            with self._keep_lease(run):
                status = self._drive(run)
            bound.info("run_step_finished", status=status, engine=run.engine)
        except runs.LostLease:
            bound.warning("lost_lease")
        except Exception as error:
            if isinstance(error, BudgetExceeded):
                message, retry = "오늘 쓸 수 있는 모델 비용을 다 썼어요. 내일 다시 시도해 주세요.", False
            elif isinstance(error, UnreadableAnswer):
                message, retry = "러비의 답을 읽지 못했어요. 다시 시도해 주세요.", True
            else:
                message, retry = "처리하다가 문제가 생겼어요. 다시 시도해 주세요.", True
            bound.exception("failed", retry=retry)
            try:
                with self.session_factory() as session:
                    runs.fail(
                        session, run.id, run.attempts, message, retry=retry, max_failures=self.settings.max_failures
                    )
            except runs.LostLease:
                bound.warning("lost_lease")

    @contextmanager
    def _keep_lease(self, run: Run) -> Iterator[None]:
        """모델 응답이 lease보다 오래 걸려도 살아 있는 동안은 소유권을 이어 간다."""
        done = threading.Event()

        def extend() -> None:
            while not done.wait(self.settings.lease_seconds / 3):
                try:
                    with self.session_factory() as session:
                        runs.heartbeat(session, run.id, run.attempts, self.settings.lease_seconds)
                except runs.LostLease:
                    return
                except Exception:
                    log.warning("heartbeat_failed", run_id=str(run.id))

        thread = threading.Thread(target=extend, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()

    # ---- 실행 한 건 ----

    def _prepare(self, run: Run) -> Run:
        """판단 전에 코드가 하는 일: 판단기 고정, 사용자가 바꾼 프로필 반영, 네 가지 조건 대조."""
        with self.session_factory() as session:
            row = runs.lock_owned(session, run.id, run.attempts)
            row.engine = row.engine or default_engine(self.settings)
            if row.event_type == "USER_PROFILE_UPDATED" and not row.profile_applied:
                if patch := row.payload.get("facts_patch"):
                    career.update_profile(session, row.user_id, {"facts": patch})
                    runs.add_step(session, row, "profile", detail={"facts": patch})
                row.profile_applied = True
            if row.checks is None:
                row.checks = career.four_checks(session, row.user_id, row.opportunity_id, row.occurred_at)
                runs.add_step(session, row, "checks", detail={"checks": row.checks})
            session.commit()
            return row

    def _drive(self, run: Run) -> str:
        scope = Scope(run.id, run.attempts, run.user_id, run.opportunity_id, run.occurred_at)
        model = self.model_factory(run.engine, self.settings)
        agent = graph.build_agent(model, scope, run.engine, self.settings, self.session_factory, self.checkpointer)
        config = graph.run_config(run)
        repaired = False

        # 처음이면 이벤트를 넣고, 중간에 멈춘 실행이면 체크포인트가 가리키는 곳부터 잇는다.
        for _ in range(MAX_ROUNDS):
            state = agent.get_state(config)
            messages = state.values.get("messages", []) if state.values else []
            if state.interrupts:
                answers = self._answers(run, messages)
                if answers is None:
                    return self._wait(run, messages)
                step = Command(resume={"decisions": answers})
            elif state.next:
                step = None
            elif not messages:
                step = {"messages": [graph.event_message(run)]}
            else:
                if given := decision.parse(text_of(messages[-1])):
                    self._finish(run, given)
                    self.checkpointer.delete_thread(str(run.id))
                    return "done"
                if repaired:
                    break
                repaired = True
                step = {"messages": [{"role": "user", "content": REPAIR}]}
            # sync: 다음 단계로 가기 전에 체크포인트를 남긴다. 여기서 죽어도 쓰기는 두 번 실행되지 않는다.
            agent.invoke(step, config=config, durability="sync")
        raise UnreadableAnswer

    def _answers(self, run: Run, messages: list) -> list[dict] | None:
        """멈춘 쓰기 호출마다 승인 요청을 만들고, 모두 답이 나왔으면 순서대로 돌려준다. 아직이면 None."""
        calls = [c for c in messages[-1].tool_calls if c["name"] in WRITE_TOOLS]
        answers = []
        with self.session_factory() as session:
            row = runs.lock_owned(session, run.id, run.attempts)
            for call in calls:
                known = session.scalar(
                    select(Approval).where(Approval.run_id == run.id, Approval.tool_call_id == call["id"])
                )
                approval = known or approvals.propose(session, row, call["id"], call["name"], call["args"])
                if known is None:
                    blocked = approval.status == "blocked"
                    runs.add_step(
                        session,
                        row,
                        "blocked" if blocked else "asked",
                        call["name"],
                        ok=not blocked,
                        detail={"approval_id": str(approval.id), "reason": approval.reason},
                    )
                answers.append((call, approval.status, approval.content, approval.proposed, approval.reason))
            session.commit()
        if any(status == "pending" for _, status, *_ in answers):
            return None
        out = []
        for call, status, content, proposed, reason in answers:
            if status == "blocked":
                out.append({"type": "reject", "message": f"검사에서 막혔어요: {reason}"})
            elif status == "rejected":
                out.append({"type": "reject", "message": reason or "사용자가 거절했어요"})
            elif content != proposed:
                args = {**call["args"], "content": content}
                out.append({"type": "edit", "edited_action": {"name": call["name"], "args": args}})
            else:
                out.append({"type": "approve"})
        return out

    def _wait(self, run: Run, messages: list) -> str:
        with self.session_factory() as session:
            row = runs.lock_owned(session, run.id, run.attempts)
            row.status, row.lease_until = "waiting_approval", None
            row.note = text_of(messages[-1]).strip()
            session.flush()
            # 승인 요청을 저장한 뒤 여기까지 오는 사이에 사용자가 이미 답했을 수 있다.
            runs.resume_if_answered(session, run.id)
            session.commit()
        return "waiting_approval"

    def _finish(self, run: Run, given: decision.Decision) -> None:
        with self.session_factory() as session:
            row = runs.lock_owned(session, run.id, run.attempts)
            decision.apply(row, given, called_tools(session, row.id))
            career.record_outcome(session, row.event_id, row.user_id, row.opportunity_id, row.decision)
            runs.add_step(
                session,
                row,
                "decision",
                row.decision,
                detail={"reason": row.reason, "issues": row.issues, "model_decision": row.model_decision},
            )
            row.status, row.finished_at, row.lease_until, row.error = "done", func.now(), None, None
            session.commit()

    def beat(self) -> None:
        with self.session_factory() as session:
            values = {"engine": default_engine(self.settings), "seen_at": func.now()}
            session.execute(
                insert(WorkerStatus)
                .values(name="worker", **values)
                .on_conflict_do_update(index_elements=["name"], set_=values)
            )
            session.commit()


def called_tools(session: Session, run_id: uuid.UUID) -> list[str]:
    """실제로 성공한 도구 호출."""
    return list(
        session.scalars(
            select(RunStep.name)
            .where(RunStep.run_id == run_id, RunStep.kind == "tool", RunStep.ok)
            .order_by(RunStep.id)
        )
    )


def main() -> None:
    settings = get_settings()
    if os.getenv("LANGSMITH_TRACING", "").lower() == "true" and not os.getenv("LANGSMITH_API_KEY"):
        os.environ["LANGSMITH_TRACING"] = "false"  # 키 없이 켜면 전송 실패 경고만 쌓인다
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    checkpointer, pool = graph.open_checkpointer(settings.database_url)
    worker = Worker(checkpointer, settings)
    log.info("worker_started", engine=default_engine(settings))
    beaten = 0.0
    while not stopping:
        if time.monotonic() - beaten > 10:
            worker.beat()
            beaten = time.monotonic()
        if not worker.work_once():
            time.sleep(settings.poll_seconds)
    pool.close()


if __name__ == "__main__":
    main()
