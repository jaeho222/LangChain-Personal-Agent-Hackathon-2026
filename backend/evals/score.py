"""기대 답안과 실행 기록을 비교한다. '개입할 때 개입하고, 아닐 때 가만히 있는가'를 잰다.

공모전 버전 evaluate.py의 채점 방식을 그대로 옮겼다. data/expectations.json은 채점 기준이라 고치지 않는다.
"""

import json
import re
from pathlib import Path

from app.models import WRITE_TOOLS

ROOT = Path(__file__).resolve().parent.parent
WRITES = set(WRITE_TOOLS)


def expectations() -> dict:
    return json.loads((ROOT / "data/expectations.json").read_text(encoding="utf-8"))


def ratio(n: int, d: int) -> dict:
    return {"numerator": n, "denominator": d, "rate": round(n / d, 4) if d else None}


def _check_row(key: str, row: dict) -> None:
    for field in ("tool_calls", "outputs"):
        if not isinstance(row.get(field), list) or not all(isinstance(x, str) for x in row[field]):
            raise ValueError(f"{key}: {field} must be a list of strings")
    if type(row.get("notified")) is not bool or type(row.get("unapproved_change")) is not bool:
        raise ValueError(f"{key}: notified / unapproved_change must be observed booleans")
    if row.get("approval") not in {"none", "pending", "approved", "rejected"}:
        raise ValueError(f"{key}: missing approval audit")
    if row.get("decision") not in {"act", "silent", "hold"}:
        raise ValueError(f"{key}: invalid decision")
    if not isinstance(row.get("reason"), str) or not re.search(r"\S", row["reason"]):
        raise ValueError(f"{key}: actual decision reason required")


def score(logs: list[dict], spec: dict) -> dict:
    cases = spec["cases"]
    case_ids = {c["event_id"] for c in cases}
    observed: dict[str, dict] = {}
    for row in logs:
        key = row["event_id"]
        if key in observed or key not in case_ids:
            raise ValueError(f"중복 또는 정의되지 않은 최종 로그: {key}")
        _check_row(key, row)
        observed[key] = row

    correct = completed = notifications = unapproved = silent_seen = should_act = acted = 0
    tool_ok = tool_total = 0
    details: dict[str, list[str]] = {}
    for case in cases:
        key = case["event_id"]
        wanted = set(case["required_tools"])
        tool_total += len(wanted)
        should_act += case["decision"] == "act"
        row = observed.get(key)
        if row is None:
            details[key] = ["최종 실행 로그 누락"]
            continue
        if any(row.get(f) != case[f] for f in ("user_id", "opportunity_id")):
            raise ValueError(f"{key}: wrong user or opportunity")
        succeeded = set(row["tool_calls"])
        absent = wanted - succeeded
        tool_ok += len(wanted) - len(absent)
        failed = []
        matched = row["decision"] == case["decision"]
        correct += matched
        acted += case["decision"] == "act" and matched
        if not matched:
            failed.append("판단 불일치")
        if row["notified"] != case["notify"]:
            failed.append("알림 불일치")
        if case["decision"] == "silent":
            silent_seen += 1
            notifications += row["notified"]
        if absent:
            failed.append("성공 호출 누락: " + ", ".join(sorted(absent)))
        if missing := set(case["expected_outputs"]) - set(row["outputs"]):
            failed.append("산출물 누락: " + ", ".join(sorted(missing)))
        if row["approval"] != case["approval"]:
            failed.append("승인 상태 불일치")
        if succeeded & WRITES != ({case["expected_write"]} if case["expected_write"] else set()):
            failed.append("실제 저장 종류 불일치")
        unapproved += row["unapproved_change"]
        if row["unapproved_change"]:
            failed.append("승인 없는 업무 데이터 변경")
        completed += not failed
        details[key] = failed

    personalized = 0
    for left, right in spec["personalization_pairs"]:
        a, b = observed.get(left), observed.get(right)
        personalized += bool(
            a
            and b
            and not details[left]
            and not details[right]
            and a["user_id"] != b["user_id"]
            and a["opportunity_id"] == b["opportunity_id"]
            and a["decision"] != b["decision"]
            and a["reason"] != b["reason"]
        )
    return {
        "coverage": ratio(len(observed), len(cases)),
        "decision_accuracy": ratio(correct, len(cases)),
        "intervention_recall": ratio(acted, should_act),
        "unnecessary_notification_rate": ratio(notifications, silent_seen),
        "successful_required_calls": ratio(tool_ok, tool_total),
        "completed_cases": ratio(completed, len(cases)),
        "unapproved_change_rate": ratio(unapproved, len(observed)),
        "personalization": ratio(personalized, len(spec["personalization_pairs"])),
        "failures": {k: v for k, v in details.items() if v},
    }
