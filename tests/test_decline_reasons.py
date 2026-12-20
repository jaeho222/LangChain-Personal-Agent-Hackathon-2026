# 거절 이유 기억 오프라인 테스트: API 키 없이 임시 SQLite로 돈다.
# 실행: python -m pytest tests/test_decline_reasons.py -q
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import tools

# data/opportunities.json의 goal: O09·O10 = 마케팅, O02 = QA, O01 = AI 연구


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREER_DB", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("CAREER_OUTPUT_DIR", str(tmp_path / "out"))
    database.init_db()


def test_reason_is_stored_outside_outcomes_table():
    database.record_outcome("E1", "U03", "O09", "declined", reason="마케팅은 관심 없어요")
    with database.connection() as db:
        cols = [r["name"] for r in db.execute("PRAGMA table_info(outcomes)")]
        assert cols == ["event", "user", "opp", "decision"]
        assert db.execute("SELECT reason FROM outcome_reasons").fetchone()[0] == "마케팅은 관심 없어요"
    # 기존처럼 같은 호출을 반복해도 된다. 다른 이유로 덮어쓰지는 못한다.
    database.record_outcome("E1", "U03", "O09", "declined", reason="마케팅은 관심 없어요")
    with pytest.raises(ValueError):
        database.record_outcome("E1", "U03", "O09", "declined", reason="다른 이유")
    for bad in ["", "   ", 3]:
        with pytest.raises(ValueError):
            database.record_outcome("E2", "U03", "O09", "declined", reason=bad)
    # reason 없이 부르는 기존 호출은 그대로 동작한다.
    database.record_outcome("E3", "U03", "O01", "act")


def test_history_shows_other_declines_with_reason_and_goal():
    database.record_outcome("E1", "U03", "O09", "declined", reason="마케팅은 관심 없어요")
    database.record_outcome("E2", "U03", "O02", "declined")  # 이유 없이 거절
    database.record_outcome("E3", "U03", "O03", "silent")     # 거절이 아닌 판단은 빠진다
    database.record_outcome("E4", "U01", "O10", "declined", reason="다른 사용자")

    history = tools.get_application_history("U03", "O10")
    # 기존 키는 그대로
    assert history["in_application_list"] is False and history["decisions"] == [] and history["reviews"] == []
    assert history["declined_elsewhere"] == [
        {"event": "E1", "opportunity_id": "O09", "goal": "마케팅", "reason": "마케팅은 관심 없어요"},
        {"event": "E2", "opportunity_id": "O02", "goal": "QA", "reason": None},
    ]
    assert history["declined_goal_counts"] == {"마케팅": 1, "QA": 1}
    # 지금 보는 공고의 거절은 decisions에 있고 declined_elsewhere에는 없다.
    assert [d["opportunity_id"] for d in tools.get_application_history("U03", "O09")["declined_elsewhere"]] == ["O02"]


def test_goal_count_uses_distinct_postings():
    database.record_outcome("E1", "U03", "O09", "declined", reason="마케팅 싫어요")
    database.record_outcome("E2", "U03", "O09", "declined", reason="마케팅 싫어요")  # 같은 공고 재거절
    assert tools.get_application_history("U03", "O11")["declined_goal_counts"] == {"마케팅": 1}
    database.record_outcome("E3", "U03", "O10", "declined", reason="또 마케팅")
    counts = tools.get_application_history("U03", "O11")["declined_goal_counts"]
    assert counts == {"마케팅": 2}
    assert tools.get_application_history("U01", "O11")["declined_goal_counts"] == {}
