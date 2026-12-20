# 스펙 전체 수정(update_user_profile) 오프라인 테스트: API 키 없이 임시 SQLite로 돈다.
# 실행: python -m pytest tests/test_profile_update.py -q
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import tools

NOW = "2026-11-20T10:00:00+09:00"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREER_DB", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("CAREER_OUTPUT_DIR", str(tmp_path / "out"))
    database.init_db()


def test_update_every_field_and_tools_see_it():
    assert "update_user_profile" not in {fn.__name__ for fn in tools.TOOLS}  # Tool이 아니다
    assert tools.check_eligibility("U03", "O01", NOW)["status"] == "unknown"  # 학년 누락
    assert "PyTorch" in tools.analyze_skill_gap("U03", "O01")["preferred_missing"]

    user = database.update_user_profile("U03", {
        "goals": ["AI 연구"],
        "skills": ["Python", "PyTorch"],
        "certificates": ["SQLD"],
        "unavailable": [{"start": "2026-12-20", "end": "2027-03-01", "reason": "교환학생"}],  # O01 기간 전체
        "facts": {"year": 3},
    })
    saved = tools.get_user_profile("U03")
    assert saved == user
    assert saved["goals"] == ["AI 연구"] and saved["certificates"] == ["SQLD"]
    assert tools.check_eligibility("U03", "O01", NOW)["status"] == "eligible"
    assert "PyTorch" in tools.analyze_skill_gap("U03", "O01")["preferred_matched"]
    assert tools.check_schedule("U03", "O01")["status"] == "conflict"


def test_facts_merge_and_none_removes():
    before = tools.get_user_profile("U01")
    database.update_user_profile("U01", {"facts": {"year": 4, "winter_commitment": None}})
    facts = tools.get_user_profile("U01")["facts"]
    assert facts["year"] == 4 and "winter_commitment" not in facts
    assert facts["school"] == before["facts"]["school"]  # 나머지 사실은 그대로
    # 바꾸지 않은 필드도 그대로
    after = tools.get_user_profile("U01")
    assert after["skills"] == before["skills"] and after["projects"] == before["projects"]


def test_unavailable_none_means_unknown_schedule():
    database.update_user_profile("U01", {"unavailable": None})
    assert tools.check_schedule("U01", "O01")["status"] == "unknown"


@pytest.mark.parametrize("changes", [
    {},
    {"name": "바꾼 이름"},                       # 허용하지 않는 필드
    {"skills": "Python"},                       # 목록이 아님
    {"goals": ["AI 연구", ""]},                  # 빈 문자열
    {"facts": ["year", 3]},                     # facts는 객체
    {"unavailable": [{"start": "2027-02-01", "end": "2027-01-01", "reason": "역순"}]},
    {"unavailable": [{"start": "2027-13-01", "end": "2027-12-31", "reason": "잘못된 날짜"}]},
    {"unavailable": [{"start": "2027-01-01", "end": "2027-01-02"}]},  # reason 누락
    {"skills": ["Go"], "certificates": [1]},    # 하나라도 틀리면 전부 취소
])
def test_invalid_changes_change_nothing(changes):
    before = tools.get_user_profile("U01")
    with pytest.raises(ValueError):
        database.update_user_profile("U01", changes)
    assert tools.get_user_profile("U01") == before


def test_unknown_user():
    with pytest.raises(KeyError):
        database.update_user_profile("U99", {"skills": ["Python"]})
