"""스펙 전체 수정. 공모전 버전 test_profile_update.py의 13개를 옮겼다."""

import pytest
from conftest import NOW

from agent.tools import ALLOWED
from app import career


def test_update_every_field_and_tools_see_it(session):
    assert not any("update_user" in name or "profile" in name for name in ALLOWED - {"get_user_profile"})
    assert career.eligibility(session, "U03", "O01", NOW)["status"] == "unknown"  # 학년 누락
    assert "PyTorch" in career.skill_gap(session, "U03", "O01")["preferred_missing"]
    career.update_profile(
        session,
        "U03",
        {
            "goals": ["AI 연구"],
            "skills": ["Python", "PyTorch"],
            "certificates": ["SQLD"],
            "unavailable": [{"start": "2026-12-20", "end": "2027-03-01", "reason": "교환학생"}],
            "facts": {"year": 3},
        },
    )
    session.commit()
    session.expire_all()
    saved = career.profile(session, "U03")
    assert saved["goals"] == ["AI 연구"] and saved["certificates"] == ["SQLD"]
    assert career.eligibility(session, "U03", "O01", NOW)["status"] == "eligible"
    assert "PyTorch" in career.skill_gap(session, "U03", "O01")["preferred_matched"]
    assert career.schedule(session, "U03", "O01")["status"] == "conflict"


def test_facts_merge_and_none_removes(session):
    before = career.profile(session, "U01")
    career.update_profile(session, "U01", {"facts": {"year": 4, "winter_commitment": None}})
    after = career.profile(session, "U01")
    assert after["facts"]["year"] == 4 and "winter_commitment" not in after["facts"]
    assert after["facts"]["school"] == before["facts"]["school"]
    assert after["skills"] == before["skills"] and after["projects"] == before["projects"]


def test_unavailable_none_means_unknown_schedule(session):
    career.update_profile(session, "U01", {"unavailable": None})
    session.commit()
    session.expire_all()
    assert career.schedule(session, "U01", "O01")["status"] == "unknown"


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"name": "바꾼 이름"},  # 허용하지 않는 필드
        {"skills": "Python"},  # 목록이 아님
        {"goals": ["AI 연구", ""]},  # 빈 문자열
        {"facts": ["year", 3]},  # facts는 객체
        {"unavailable": [{"start": "2027-02-01", "end": "2027-01-01", "reason": "역순"}]},
        {"unavailable": [{"start": "2027-13-01", "end": "2027-12-31", "reason": "잘못된 날짜"}]},
        {"unavailable": [{"start": "2027-01-01", "end": "2027-01-02"}]},  # reason 누락
        {"skills": ["Go"], "certificates": [1]},  # 하나라도 틀리면 전부 취소
    ],
)
def test_invalid_changes_change_nothing(session, changes):
    before = career.profile(session, "U01")
    with pytest.raises(ValueError):
        career.update_profile(session, "U01", changes)
    session.commit()
    session.expire_all()
    assert career.profile(session, "U01") == before


def test_unknown_user(session):
    with pytest.raises(KeyError):
        career.update_profile(session, "U99", {"skills": ["Python"]})
