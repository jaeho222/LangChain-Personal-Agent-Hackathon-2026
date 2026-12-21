@echo off
chcp 65001 > nul
cd /d "%~dp0"
set PYTHONUTF8=1
python -c "import fastapi, uvicorn, deepagents" 2> nul || python -m pip install -r requirements.txt
if not exist .env copy .env.example .env > nul
echo 토뽀를 켜는 중이에요. 이 창을 닫으면 꺼져요.
start "" http://localhost:8000
python -m uvicorn server:app --port 8000
pause
