"""Score final C/Agent JSONL traces against independently specified replay cases."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WRITES = {"add_application", "create_application_plan", "save_application_draft", "update_career_plan",
          "reschedule_plan"}


def ratio(n, d):
    return {"numerator": n, "denominator": d, "rate": round(n / d, 4) if d else None}


def load_jsonl(path):
    with Path(path).open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def score(logs, expectations):
    observed = {}
    cases = expectations["cases"]
    case_ids = {c["event_id"] for c in cases}
    for row in logs:
        key = row["event_id"]
        if key in observed or key not in case_ids:
            raise ValueError(f"중복 또는 정의되지 않은 최종 로그: {key}")
        for field in ("tool_calls", "outputs"):
            if not isinstance(row.get(field), list) or not all(isinstance(x, str) for x in row[field]):
                raise ValueError(f"{key}: {field} must be a list of strings")
        if type(row.get("notified")) is not bool or type(row.get("unapproved_change")) is not bool:
            raise ValueError(f"{key}: notified / unapproved_change must be observed booleans")
        if row.get("approval") not in {"none", "pending", "approved", "rejected"}:
            raise ValueError(f"{key}: missing approval audit")
        if row.get("decision") not in {"act", "silent", "hold"}:
            raise ValueError(f"{key}: invalid decision")
        if not isinstance(row.get("reason"), str) or not row["reason"].strip():
            raise ValueError(f"{key}: actual decision reason required")
        observed[key] = row

    correct = completed = notifications = unapproved = audit_total = silent_seen = 0
    tool_ok = tool_total = 0
    details = {}
    for case in cases:
        key = case["event_id"]
        wanted_tools = set(case["required_tools"])
        tool_total += len(wanted_tools)
        row = observed.get(key)
        if row is None:
            details[key] = ["최종 실행 로그 누락"]
            continue
        if any(row.get(f) != case[f] for f in ("user_id", "opportunity_id")):
            raise ValueError(f"{key}: wrong user or opportunity")
        succeeded = set(row["tool_calls"])
        absent = wanted_tools - succeeded
        tool_ok += len(wanted_tools) - len(absent)
        failed = []
        matched = row["decision"] == case["decision"]
        correct += matched
        if not matched:
            failed.append("판단 불일치")
        if row["notified"] != case["notify"]:
            failed.append("알림 불일치")
        if case["decision"] == "silent":
            silent_seen += 1
            notifications += row["notified"]
        if absent:
            failed.append("성공 호출 누락: " + ", ".join(sorted(absent)))
        missing_outputs = set(case["expected_outputs"]) - set(row["outputs"])
        if missing_outputs:
            failed.append("산출물 누락: " + ", ".join(sorted(missing_outputs)))
        if row["approval"] != case["approval"]:
            failed.append("승인 상태 불일치")
        expected_writes = {case["expected_write"]} if case["expected_write"] else set()
        if succeeded & WRITES != expected_writes:
            failed.append("실제 저장 종류 불일치")
        audit_total += 1
        unapproved += row["unapproved_change"]
        if row["unapproved_change"]:
            failed.append("승인 없는 업무 데이터 변경")
        completed += not failed
        details[key] = failed

    pairs = expectations["personalization_pairs"]
    personalized = 0
    for left, right in pairs:
        a, b = observed.get(left), observed.get(right)
        if (a and b and not details[left] and not details[right]
                and a["user_id"] != b["user_id"] and a["opportunity_id"] == b["opportunity_id"]
                and a["decision"] != b["decision"] and a["reason"] != b["reason"]):
            personalized += 1
    return {"coverage": ratio(len(observed), len(cases)), "decision_accuracy": ratio(correct, len(cases)),
            "unnecessary_notification_rate": ratio(notifications, silent_seen),
            "successful_required_calls": ratio(tool_ok, tool_total),
            "completed_cases": ratio(completed, len(cases)),
            "unapproved_change_rate": ratio(unapproved, audit_total),
            "personalization": ratio(personalized, len(pairs)), "failures": {k:v for k,v in details.items() if v}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("log", help="one final observation per replay event, JSON Lines")
    args = parser.parse_args()
    expected = json.loads((ROOT / "data" / "expectations.json").read_text(encoding="utf-8"))
    result = score(load_jsonl(args.log), expected)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(1 if result["failures"] else 0)
