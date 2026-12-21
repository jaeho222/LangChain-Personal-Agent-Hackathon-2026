# 담당 C · UI & 이벤트 — 실행 기록(JSONL)
# 이벤트 하나가 끝날 때마다 agent.to_log_row()가 만든 한 줄을 남긴다. 형식은 노션 "(중요*)파일 형식" 8번.
#   채점용 E01~E12  → run.jsonl   (evaluate.py가 그대로 읽는다. 다른 이벤트가 섞이면 evaluate.py가 멈추므로 분리)
#   시연용·화면 이벤트(D01~, L-) → demo.jsonl
import json
import os
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
SCORING = re.compile(r"^E\d{2}$")


def log_path() -> Path:
    """채점용 로그. 기본 logs/run.jsonl, 서버는 실행마다 runs/<id>/run.jsonl (CAREER_LOG)."""
    p = Path(os.getenv("CAREER_LOG", ROOT / "logs" / "run.jsonl"))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def demo_path() -> Path:
    return log_path().with_name("demo.jsonl")


def append(row: dict) -> dict:
    """한 줄 저장. logged_at은 평가기가 보지 않는 추적용 필드다."""
    row = {**row, "logged_at": datetime.now(KST).isoformat(timespec="microseconds")}
    p = log_path() if SCORING.match(str(row.get("event_id", ""))) else demo_path()
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def _rows(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def read(user_id: str | None = None) -> list[dict]:
    """채점용과 시연용 기록을 시간순으로 합쳐서 돌려준다 (화면용)."""
    rows = sorted(_rows(log_path()) + _rows(demo_path()), key=lambda r: r.get("logged_at", ""))
    return [r for r in rows if user_id is None or r.get("user_id") == user_id]


def clear() -> None:
    for p in (log_path(), demo_path()):
        if p.exists():
            p.unlink()
