"""화면이 쓰는 API. 공모전 버전 test_server.py에서 옮겼다. 판단은 워커가 하므로 요청은 바로 끝난다.

JSONL 로그 파일을 나누던 1개는 로그가 DB로 옮겨 가며 뺐다.
"""

import pytest
from conftest import PROFILE, approved_write, call, drain, final
from sqlalchemy import func, select, text

from app import seed
from app.models import Approval, Document, Run

KEY = {"user_id": "U01", "opportunity_id": "O01"}
PLAN = "- [ ] 2026-11-27 자기소개서 다듬기\n- [ ] 2026-11-28 지원서 제출"


def send(client, event_id):
    res = client.post("/api/events", json={"event_id": event_id})
    assert res.status_code == 202
    return res.json()


def detail(client, run, user="U01"):
    return client.get(f"/api/users/{user}/runs/{run['id']}").json()


def decide(client, approval, user="U01", **body):
    return client.post(f"/api/users/{user}/approvals/{approval['id']}/decision", json=body)


def desk(client, user="U01"):
    return client.get(f"/api/users/{user}/desk").json()


def test_screens_work_without_a_key(client):
    people = client.get("/api/users").json()
    assert [p["name"] for p in people] == ["사용자 A", "사용자 B", "사용자 C"] and all(p["fictional"] for p in people)
    assert len(client.get("/api/events").json()) == 18
    assert desk(client)["watchlist"][0]["opportunity_id"] == "O01"
    assert client.get("/api/ops").json()["worker_alive"] is False
    assert client.get("/api/users/U99/desk").status_code == 404
    assert client.post("/api/events", json={"event_id": "E99"}).status_code == 404


def test_approve_plan_then_check_step_and_reschedule(client, rules):
    run = send(client, "E08")
    drain(rules)
    seen = detail(client, run)
    asked = seen["approvals"][0]
    assert seen["status"] == "waiting_approval" and asked["tool"] == "create_application_plan"
    assert {r["kind"] for r in asked["preview"]["rows"]} == {"add"}
    assert desk(client)["plans"] == []  # 승인 전에는 저장되지 않는다
    assert decide(client, asked, action="edit", content=PLAN).status_code == 202
    drain(rules)
    seen = detail(client, run)
    assert seen["status"] == "done" and seen["outputs"] == ["checklist"]
    assert seen["approvals"][0]["proposed"] != seen["approvals"][0]["content"] == PLAN
    saved = desk(client)["plans"][0]["steps"]
    assert [s["fixed"] for s in saved] == [False, True]

    # 완료 체크는 사용자 직접 입력
    url = f"/api/users/U01/steps/{saved[0]['id']}"
    assert client.post(url, json={"done": True}).json()["plans"][0]["steps"][0]["done"]
    client.post(url, json={"done": False})
    assert client.post(url.replace("U01", "U02"), json={"done": True}).status_code == 404

    # 밀린 일정 확인 → 일정 조정 승인
    run = send(client, "D01")
    drain(rules)
    asked = detail(client, run)["approvals"][0]
    assert asked["tool"] == "reschedule_plan" and asked["preview"]["rows"][0]["kind"] == "move"
    decide(client, asked, action="approve")
    drain(rules)
    assert desk(client)["plans"][0]["steps"][0]["date"] == "2026-11-28"
    assert [r["event_id"] for r in desk(client)["runs"]] == ["D01", "E08"]


def test_reject_keeps_state_and_decline_reason(client, rules, session):
    run = send(client, "E02")
    drain(rules)
    assert send(client, "E02")["id"] == run["id"]  # 다시 보내도 새로 실행하지 않는다
    asked = detail(client, run)["approvals"][0]
    decide(client, asked, action="reject", reason="지금은 아니에요")
    drain(rules)
    seen = detail(client, run)
    assert seen["status"] == "done" and seen["approvals"][0]["status"] == "rejected"
    assert session.scalar(select(func.count(Document.id))) == 0
    url = f"/api/users/U01/runs/{run['id']}/decline"
    assert client.post(url, json={"reason": "분야가 안 맞아요"}).json()["declined"] is True
    assert client.post(url, json={"reason": "분야가 안 맞아요"}).status_code == 200
    assert client.post(url, json={"reason": "다른 이유"}).status_code == 400


def test_asking_to_reschedule_twice_opens_one_run(client, rules, session):
    url = "/api/users/U01/plans/O01/reschedule"
    assert client.post(url).status_code == 404  # 저장된 일정이 없다
    run = send(client, "E08")
    drain(rules)
    decide(client, detail(client, run)["approvals"][0], action="edit", content=PLAN)
    drain(rules)
    session.execute(text("UPDATE plan_steps SET step_date = '2026-11-20' WHERE NOT fixed"))
    session.commit()
    first, second = client.post(url).json(), client.post(url).json()
    assert first["id"] == second["id"] and first["event_id"].startswith("L-")


def test_saving_profile_rechecks_the_held_posting(client, rules):
    run = send(client, "E04")
    drain(rules)
    assert detail(client, run, "U03")["decision"] == "hold"
    url = "/api/users/U03/profile"
    assert client.post(url, json={"facts": {"year": 9}}).status_code == 400
    assert client.post(url, json={"facts": {"school": "다른 학교"}}).status_code == 422
    body = client.post(url, json={"facts": {"year": 3}}).json()
    assert body["profile"]["facts"]["year"] == 3
    drain(rules)
    again = detail(client, body["rechecking"], "U03")
    assert again["event_type"] == "USER_PROFILE_UPDATED" and again["decision"] == "act"
    # 확인할 것이 남지 않았으면 다시 살펴보지 않는다
    assert client.post(url, json={"goals": ["AI 연구"]}).json()["rechecking"] is None


def test_events_are_judged_in_the_background(client, rules):
    ids = [send(client, e)["id"] for e in ("E01", "E02")]
    assert {r["status"] for r in desk(client)["runs"]} == {"queued"}
    drain(rules)
    seen = {r["id"]: r for r in desk(client)["runs"]}
    assert seen[ids[0]]["decision"] == "silent" and seen[ids[1]]["status"] == "waiting_approval"
    assert client.get("/api/users").json()[0]["waiting"] == 1


def test_decide_only_once(client, rules, session):
    run = send(client, "E02")
    drain(rules)
    asked = detail(client, run)["approvals"][0]
    assert decide(client, asked, user="U02", action="approve").status_code == 404
    assert decide(client, asked, action="approve").status_code == 202
    drain(rules)
    assert decide(client, asked, action="approve").status_code == 202  # 같은 답은 처음 결과를 돌려준다
    assert decide(client, asked, action="reject").status_code == 409
    drain(rules)
    assert session.scalar(select(func.count(Document.id))) == 1
    document = desk(client)["documents"][0]
    url = f"/api/users/U01/documents/{document['id']}.md"
    assert client.get(url).text == asked["proposed"]
    assert client.get(url.replace("U01", "U02")).status_code == 404


def test_preview_follows_what_the_user_types(client, rules):
    run = send(client, "E08")
    drain(rules)
    url = f"/api/users/U01/approvals/{detail(client, run)['approvals'][0]['id']}/preview"
    assert len(client.post(url, json={"content": PLAN}).json()["rows"]) == 2
    assert "마감" in client.post(url, json={"content": "- [ ] 2026-12-25 제출"}).json()["error"]


def test_failed_event_can_be_sent_again(client, scripted, session):
    run = send(client, "E01")
    drain(scripted([]))  # 답이 없는 모델: 실패한다
    session.execute(text("UPDATE runs SET status = 'failed', error = '멈췄어요'"))
    session.commit()
    assert client.post(f"/api/users/U01/runs/{run['id']}/retry").json()["status"] == "queued"
    drain(scripted([call(PROFILE), final("SILENT")]))
    assert detail(client, run)["decision"] == "silent"
    assert client.post(f"/api/users/U01/runs/{run['id']}/retry").status_code == 409


@pytest.mark.parametrize("demo_mode, status", [(True, 204), (False, 403)])
def test_demo_reset(client, settings, rules, session, demo_mode, status):
    settings.demo_mode = demo_mode
    send(client, "E08")
    drain(rules)
    assert client.post("/api/demo/reset").status_code == status
    session.expire_all()
    events = set(session.scalars(select(Run.event_id)))
    assert events == (set(seed.FIRST_EVENTS) if demo_mode else {"E08"})
    if demo_mode:
        assert session.scalar(select(func.count()).select_from(Approval)) == 0


def test_deadline_with_a_saved_plan_stays_quiet(client, rules, session):
    approved_write(session, "create_application_plan", content=PLAN)
    run = send(client, "E08")
    drain(rules)
    seen = detail(client, run)
    assert seen["decision"] == "silent" and "이미 저장한" in seen["reason"] and seen["approvals"] == []
