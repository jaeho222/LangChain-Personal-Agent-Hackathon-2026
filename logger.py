# 담당 C · UI & 이벤트 — 실행 기록(JSONL)
# 이벤트 하나가 끝날 때마다 agent.to_log_row()가 만든 한 줄을 logs/*.jsonl에 덧붙인다.
# 형식은 노션 "(중요*)파일 형식" 8번, evaluate.py가 그대로 읽는다.
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))


def log_path() -> Path:
    """기본 logs/run.jsonl. 시연·재생마다 나누려면 CAREER_LOG에 경로를 지정한다."""
    p = Path(os.getenv("CAREER_LOG", ROOT / "logs" / "run.jsonl"))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def append(row: dict) -> dict:
    """평가 로그 한 줄을 저장한다. logged_at은 평가기가 보지 않는 추적용 필드다."""
    row = {**row, "logged_at": datetime.now(KST).isoformat(timespec="seconds")}
    with log_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def read(user_id: str | None = None) -> list[dict]:
    p = log_path()
    if not p.exists():
        return []
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if user_id is None or r.get("user_id") == user_id]


def clear() -> None:
    p = log_path()
    if p.exists():
        p.unlink()
