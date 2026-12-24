"""공고 수집기가 보낼 신호를 대신 보낸다. 서버는 받았다고만 답하고, 판단은 워커가 한다.

python scripts/send_event.py            보낼 수 있는 이벤트
python scripts/send_event.py E06 E07    고른 이벤트를 순서대로
python scripts/send_event.py --all      전부
"""

import json
import os
import sys
import urllib.error
import urllib.request

SERVER = os.getenv("LOVVY_URL", "http://localhost:3000")


def call(path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(SERVER + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        return {"error": json.loads(error.read()).get("detail", str(error))}
    except urllib.error.URLError:
        sys.exit(f"서버에 연결할 수 없어요. docker compose up을 먼저 실행해 주세요. ({SERVER})")


def main(argv: list[str]) -> None:
    events = call("/api/events")
    if not argv:
        for e in events:
            state = "받음" if e["status"] else ""
            print(f"{e['event_id']:<4} {e['type']:<22} {e['user_name']}  {e['posting']['title']}  {state}")
        return
    for event_id in [e["event_id"] for e in events] if "--all" in argv else argv:
        result = call("/api/events", {"event_id": event_id})
        print(f"{event_id}: {result.get('error') or '보냈어요'}")


if __name__ == "__main__":
    main(sys.argv[1:])
