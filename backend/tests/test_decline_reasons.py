"""거절 이유 기억. 공모전 버전 test_decline_reasons.py의 3개를 옮겼다. O09·O10은 마케팅, O02는 QA다."""

import pytest

from app import career
from app.models import Outcome


def test_reason_is_kept_and_cannot_be_overwritten(session):
    def decline(event, opp, **kw):
        career.record_outcome(session, event, "U03", opp, "declined", **kw)

    decline("E1", "O09", reason="마케팅은 관심 없어요")
    decline("E1", "O09", reason="마케팅은 관심 없어요")  # 같은 답은 여러 번 보내도 된다
    assert session.get(Outcome, ("E1", "U03", "O09", "reply")).reason == "마케팅은 관심 없어요"
    with pytest.raises(ValueError):
        decline("E1", "O09", reason="다른 이유")
    for bad in ["", "   ", 3]:
        with pytest.raises(ValueError):
            decline("E2", "O09", reason=bad)
    # 판단과 사용자의 대답은 따로 남는다.
    career.record_outcome(session, "E1", "U03", "O09", "act")
    with pytest.raises(ValueError):
        career.record_outcome(session, "E1", "U03", "O09", "silent")


def test_history_shows_other_declines_with_reason_and_goal(session):
    career.record_outcome(session, "E1", "U03", "O09", "declined", reason="마케팅은 관심 없어요")
    career.record_outcome(session, "E2", "U03", "O02", "declined")  # 이유 없이 거절
    career.record_outcome(session, "E3", "U03", "O03", "silent")  # 거절이 아닌 판단은 빠진다
    career.record_outcome(session, "E4", "U01", "O10", "declined", reason="다른 사용자")

    history = career.history(session, "U03", "O10")
    assert history["in_application_list"] is False and history["decisions"] == [] and history["reviews"] == []
    assert history["declined_elsewhere"] == [
        {"event": "E1", "opportunity_id": "O09", "goal": "마케팅", "reason": "마케팅은 관심 없어요"},
        {"event": "E2", "opportunity_id": "O02", "goal": "QA", "reason": None},
    ]
    assert history["declined_goal_counts"] == {"마케팅": 1, "QA": 1}
    # 지금 보는 공고의 거절은 decisions에 있고 declined_elsewhere에는 없다.
    assert [d["opportunity_id"] for d in career.history(session, "U03", "O09")["declined_elsewhere"]] == ["O02"]


def test_goal_count_uses_distinct_postings(session):
    def counts(user):
        return career.history(session, user, "O11")["declined_goal_counts"]

    career.record_outcome(session, "E1", "U03", "O09", "declined", reason="마케팅 싫어요")
    career.record_outcome(session, "E2", "U03", "O09", "declined", reason="마케팅 싫어요")  # 같은 공고 재거절
    assert counts("U03") == {"마케팅": 1}
    career.record_outcome(session, "E3", "U03", "O10", "declined", reason="또 마케팅")
    assert counts("U03") == {"마케팅": 2}
    assert counts("U01") == {}
