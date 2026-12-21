# 담당 C — 공고 패킷 보내기 (시연용)
# 실제 서비스라면 공고 수집기가 보낼 "새 공고가 올라왔다"는 신호를, 터미널에서 러비 서버로 보낸다.
# 서버는 바로 받았다고만 답하고, 판단은 혼자 한다. 잘 맞으면 앱에 배너가 뜨고, 아니면 조용히 기록만 남는다.
#
#   python send_event.py E02            # 이벤트 하나
#   python send_event.py E01 E02 E03    # 여러 개 (서버가 순서대로 판단)
#   python send_event.py --all          # 채점용 E01~E12 전체
#   python send_event.py --demo         # 시연용 D01~D06
#   python send_event.py --list         # 보낼 수 있는 이벤트 목록
import json
import os
import sys
import urllib.error
import urllib.request

SERVER = os.getenv("LOVEY_SERVER", "http://localhost:8000")


def call(path, body=None):
    req = urllib.request.Request(SERVER + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": json.loads(e.read().decode()).get("detail", str(e))}
    except urllib.error.URLError:
        sys.exit(f"서버에 연결할 수 없어요. start.bat(또는 uvicorn server:app --port 8000)을 먼저 켜 주세요. ({SERVER})")


def main(argv):
    meta = call("/api/meta")
    events = meta["events"]
    if not argv or "--list" in argv:
        for e in events:
            o = meta["opportunities"].get(e["opportunity_id"], {})
            print(f"{e['event_id']:<4} {e['type']:<22} {e['user_id']}  {o.get('title', '')}{'  (완료)' if e['done'] else ''}")
        return
    ids = [a for a in argv if not a.startswith("--")]
    if "--all" in argv:
        ids += [e["event_id"] for e in events if e["source"] == "scoring"]
    if "--demo" in argv:
        ids += [e["event_id"] for e in events if e["source"] == "demo"]
    for i in ids:
        r = call("/api/events", {"event_id": i})
        print(f"{i}: {'보냈어요 (러비가 판단 중)' if 'error' not in r else r['error']}")


if __name__ == "__main__":
    main(sys.argv[1:])
