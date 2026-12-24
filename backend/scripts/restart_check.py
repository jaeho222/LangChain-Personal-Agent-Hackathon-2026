"""승인 대기가 서버를 통째로 껐다 켠 뒤에도 이어지는지 확인한다. CI가 docker compose down 앞뒤로 부른다.

python scripts/restart_check.py before   미리 도착한 제안이 답을 기다릴 때까지 기다린다
python scripts/restart_check.py after    그 제안을 승인하고, 문서가 정확히 하나 저장되는지 본다
"""

import json
import sys
import time

from send_event import call


def wait_for(status: str) -> dict:
    for _ in range(60):
        runs = call("/api/users/U01/desk")["runs"]
        run = next(r for r in runs if r["event_id"] == "E02")
        if run["status"] == status:
            return run
        time.sleep(1)
    sys.exit(f"E02가 {status}가 되지 않음: {json.dumps(run, ensure_ascii=False)}")


run = wait_for("waiting_approval")
if sys.argv[1] == "after":
    detail = call(f"/api/users/U01/runs/{run['id']}")
    url = f"/api/users/U01/approvals/{detail['approvals'][0]['id']}/decision"
    for _ in range(2):  # 같은 답을 두 번 보내도 한 번만 저장된다
        assert call(url, {"action": "approve"})["error"] is None
    wait_for("done")
    documents = call("/api/users/U01/desk")["documents"]
    assert len(documents) == 1, documents
print("ok")
