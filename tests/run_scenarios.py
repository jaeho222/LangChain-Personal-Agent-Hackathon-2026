# 실제 모델로 data/events.json 12개 이벤트를 순서대로 재생하고 평가 로그(JSONL)를 남긴다.
# 필요: .env에 ANTHROPIC_API_KEY
# 실행: python tests/run_scenarios.py            -> logs/run.jsonl 생성 후 evaluate.py 채점
#       python tests/run_scenarios.py E02 E03    -> 일부 이벤트만
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 실행마다 새 DB와 출력 폴더를 쓴다(B 가이드: CAREER_DB / CAREER_OUTPUT_DIR).
RUN_DIR = Path(tempfile.mkdtemp(prefix="career-run-"))
os.environ.setdefault("CAREER_DB", str(RUN_DIR / "career.sqlite3"))
os.environ.setdefault("CAREER_OUTPUT_DIR", str(RUN_DIR / "outputs"))

import agent as agent_mod  # noqa: E402
import database  # noqa: E402
import evaluate  # noqa: E402
from approval import decide  # noqa: E402

# 시연용 사용자 선택. 지정 안 된 이벤트의 승인 요청은 승인한다.
USER_CHOICES = {"E10": {"type": "reject", "message": "QA 직무는 지금 관심 없어요"}}


def main(only: list[str]):
    database.init_db()
    events = json.loads((ROOT / "data/events.json").read_text(encoding="utf-8"))
    if only:
        events = [e for e in events if e["event_id"] in only]
    ag = agent_mod.build_agent()
    log_path = ROOT / "logs" / "run.jsonl"
    log_path.parent.mkdir(exist_ok=True)
    rows = []
    for ev in events:
        if ev["type"] == "USER_PROFILE_UPDATED":
            database.update_user_facts(ev["user_id"], ev["payload"]["facts_patch"])
        before = agent_mod.business_snapshot()
        out = agent_mod.run_event(ag, ev)
        approval = "none"
        while out["status"] == "waiting_approval":
            choice = USER_CHOICES.get(ev["event_id"], {"type": "approve"})
            for p in out["pending"]:
                print(f"  [승인 요청] {p['name']} -> {choice['type']}")
            decided = decide(ev["event_id"], out["pending"], [choice] * len(out["pending"]))
            out = agent_mod.resume_event(ag, out["thread_id"], decided, ev)
            approval = "approved" if "approved" in (approval, out["approval"]) else out["approval"]
        row = agent_mod.to_log_row(ev, out, approval, before, agent_mod.business_snapshot())
        if row["decision"] in ("act", "silent", "hold"):
            database.record_outcome(ev["event_id"], ev["user_id"], ev["opportunity_id"], row["decision"])
        rows.append(row)
        print(f"{ev['event_id']} {ev['type']:<22} {row['decision'] or '?':<6} {row['approval']:<9} {row['reason']}")
    log_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"\n로그: {log_path}\n출력 파일: {RUN_DIR / 'outputs'}")
    if not only:
        expected = json.loads((ROOT / "data/expectations.json").read_text(encoding="utf-8"))
        print(json.dumps(evaluate.score(rows, expected), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
