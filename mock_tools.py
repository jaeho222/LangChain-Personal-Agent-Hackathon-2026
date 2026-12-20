# 임시(mock) Tool — 김님의 tools.py가 오기 전까지 agent.py 개발용.
# Tool 이름은 노션 Tool 목록과 같다. 인자/반환 형식은 아직 합의 전이므로 "제안"일 뿐이다.
# 합의 후 agent.py의 import만 `from tools import ...`로 바꾸면 교체된다.

from langchain_core.tools import tool

_USERS = {
    "user_a": {
        "user_id": "user_a",
        "name": "테스트A",
        "goal": "AI 엔지니어 인턴",
        "skills": ["python", "pytorch", "sql"],
        "certificates": ["정보처리기사"],
        "grade": 4,
        "schedule_blocks": [{"start": "2027-01-05", "end": "2027-05-31", "title": "미국 교환학생"}],
    },
    "user_b": {
        "user_id": "user_b",
        "name": "테스트B",
        "goal": "백엔드 개발자 인턴",
        "skills": ["java", "spring", "sql"],
        "certificates": [],
        "grade": 3,
        "schedule_blocks": [],
    },
}

_OPPS = {
    "opp_001": {
        "opportunity_id": "opp_001",
        "title": "AI 엔지니어 인턴",
        "company": "예시AI",
        "deadline": "2026-12-27",
        "period": {"start": "2027-02-01", "end": "2027-04-30"},
        "required_skills": ["python", "pytorch"],
        "preferred_skills": ["langchain", "docker"],
        "eligibility": {"min_grade": 3},
    },
    "opp_002": {
        "opportunity_id": "opp_002",
        "title": "AI 연구 인턴 (미국 현지)",
        "company": "예시랩",
        "deadline": "2026-12-30",
        "period": {"start": "2027-03-01", "end": "2027-08-31"},
        "required_skills": ["python"],
        "preferred_skills": [],
        "eligibility": {"min_grade": 4},
    },
}

_HISTORY = {"user_a": {"applications": [], "rejected": []}, "user_b": {"applications": [], "rejected": []}}


@tool
def get_user_profile(user_id: str) -> dict:
    """사용자 프로필과 취업 목표를 조회한다."""
    return _USERS.get(user_id, {"error": f"user not found: {user_id}"})


@tool
def get_opportunity(opportunity_id: str) -> dict:
    """공고 상세를 조회한다."""
    return _OPPS.get(opportunity_id, {"error": f"opportunity not found: {opportunity_id}"})


@tool
def check_eligibility(user_id: str, opportunity_id: str) -> dict:
    """지원 자격(학년 등 명확한 조건)을 확인한다."""
    u, o = _USERS.get(user_id), _OPPS.get(opportunity_id)
    if not u or not o:
        return {"error": "user or opportunity not found"}
    ok = u["grade"] >= o["eligibility"].get("min_grade", 0)
    return {"eligible": ok, "reason": "" if ok else f"최소 학년 {o['eligibility']['min_grade']} 필요"}


@tool
def check_schedule(user_id: str, opportunity_id: str) -> dict:
    """사용자 일정과 공고 활동 기간의 충돌을 확인한다."""
    u, o = _USERS.get(user_id), _OPPS.get(opportunity_id)
    if not u or not o:
        return {"error": "user or opportunity not found"}
    s, e = o["period"]["start"], o["period"]["end"]
    conflicts = [b for b in u["schedule_blocks"] if b["start"] <= e and s <= b["end"]]
    return {"conflict": bool(conflicts), "conflicts": conflicts}


@tool
def analyze_skill_gap(user_id: str, opportunity_id: str) -> dict:
    """보유 역량과 공고 요구 역량(필수/우대)을 비교한다."""
    u, o = _USERS.get(user_id), _OPPS.get(opportunity_id)
    if not u or not o:
        return {"error": "user or opportunity not found"}
    have = set(u["skills"])
    return {
        "missing_required": [s for s in o["required_skills"] if s not in have],
        "missing_preferred": [s for s in o["preferred_skills"] if s not in have],
    }


@tool
def get_application_history(user_id: str) -> dict:
    """지원 이력과 과거 추천 거절 이력을 조회한다."""
    return _HISTORY.get(user_id, {"applications": [], "rejected": []})


# ---- 쓰기 Tool (승인 필요) ----
@tool
def create_application_plan(user_id: str, opportunity_id: str, checklist: list[str]) -> dict:
    """지원 체크리스트를 생성하고 저장한다. (쓰기)"""
    return {"saved": True, "kind": "plan", "user_id": user_id, "opportunity_id": opportunity_id, "items": checklist}


@tool
def save_application_draft(user_id: str, opportunity_id: str, draft: str) -> dict:
    """자기소개서 초안을 저장한다. (쓰기)"""
    return {"saved": True, "kind": "draft", "user_id": user_id, "opportunity_id": opportunity_id, "chars": len(draft)}


@tool
def add_application(user_id: str, opportunity_id: str) -> dict:
    """지원 관리 목록에 추가한다. (쓰기)"""
    return {"saved": True, "kind": "application", "user_id": user_id, "opportunity_id": opportunity_id}


@tool
def update_career_plan(user_id: str, changes: dict) -> dict:
    """취업 준비 계획을 변경한다. (쓰기)"""
    return {"saved": True, "kind": "career_plan", "user_id": user_id, "changes": changes}


READ_TOOLS = [get_user_profile, get_opportunity, check_eligibility, check_schedule, analyze_skill_gap, get_application_history]
WRITE_TOOLS_LIST = [create_application_plan, save_application_draft, add_application, update_career_plan]
ALL_TOOLS = READ_TOOLS + WRITE_TOOLS_LIST
