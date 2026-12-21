#!/bin/sh
# 맥·리눅스: 이 파일을 실행하면 서버를 켜고 브라우저를 엽니다. 터미널을 닫으면 꺼져요.
cd "$(dirname "$0")"
export PYTHONUTF8=1
python3 -c "import fastapi, uvicorn, deepagents" 2>/dev/null || python3 -m pip install -r requirements.txt
[ -f .env ] || cp .env.example .env
( sleep 2; open http://localhost:8000 2>/dev/null || xdg-open http://localhost:8000 ) &
python3 -m uvicorn server:app --port 8000
