@echo off
chcp 65001 > nul
cd /d "%~dp0"
set PYTHONUTF8=1
rem 러비 서버(start.bat)가 켜져 있어야 합니다. 공고 패킷을 보내면 러비가 혼자 판단합니다.
if not "%~1"=="" (
  python send_event.py %*
  pause
  exit /b
)
python send_event.py --list
echo.
echo 보낼 이벤트 ID를 입력하세요. 예: E02 / E01 E02 / --all / --demo
set /p IDS=^> 
python send_event.py %IDS%
pause
