# 러비 — 개인 맞춤형 취업 에이전트 (LangChain Personal Agent Hackathon 2026)

사용자의 희망 직무·역량·일정·지원 이력을 바탕으로 맞는 기회를 스스로 골라내고, 지원 준비까지 해 주는 개인 맞춤형 취업 에이전트.

**공고 발생 → 사용자 정보 조회 → 적합성 판단 → 개입 여부 결정 → 지원 준비 → 사용자 승인 → 실행 및 기록**

> **실행은 파일 하나면 됩니다.** `.env`에 `ANTHROPIC_API_KEY`를 넣고 윈도우는 **`start.bat`**, 맥·리눅스는 **`start.sh`**를 더블클릭하세요. 필요한 패키지를 설치하고 서버를 켠 뒤 브라우저(http://localhost:8000)를 자동으로 엽니다. 배포는 필요 없습니다.

## 브랜치

| 브랜치 | 담당 | 파일 |
| --- | --- | --- |
| `feature/agent` | A · AI Agent | `agent.py` `prompts.py` `approval.py` |
| `feature/data-tools` | B · 데이터 & Tool | `database.py` `tools.py` `evaluate.py` `data/` |
| `feature/ui-events` | C · UI & 이벤트 | `server.py` `events.py` `logger.py` `static/` |

각자 자기 브랜치에서 작업하고, `main`으로 PR을 올려 합칩니다. 담당 파일 밖을 고칠 때는 미리 공유해 주세요. 공통 형식은 노션 "(중요*)파일 형식" 페이지를 따릅니다.

## 실행 방법

```bash
pip install -r requirements.txt
cp .env.example .env          # ANTHROPIC_API_KEY 입력
export PYTHONUTF8=1           # 윈도우만 (PowerShell: $env:PYTHONUTF8=1)
```

### 1. 화면으로 실행 (시연)

**가장 쉬운 방법**: 윈도우는 `start.bat`, 맥은 `start.sh`를 더블클릭하면 서버가 켜지고 브라우저가 열립니다. (처음 한 번은 패키지 설치 때문에 조금 걸려요. `.env`에 API 키를 넣어야 이벤트를 실행할 수 있어요.)

직접 실행하려면:

```bash
uvicorn server:app --port 8000
```

브라우저에서 http://localhost:8000 을 엽니다. 마이페이지 > 시연 도구(시연용)에서 사용자(A·B·C)를 고르고, `send_event.bat`(또는 `python send_event.py`)으로 공고 패킷을 보내면 러비가 실제로 판단합니다.

- 추천이면 홈에 판단 근거와 함께 카드가 뜨고, 저장이 필요한 작업은 승인 창(승인 / 내용 수정 후 승인 / 거절)이 뜹니다.
- 승인한 준비 일정은 러비's Diary 캘린더에 표시되고, 밀린 단계가 생기면 러비가 먼저 조정안을 제안합니다.
- 실행마다 `runs/<id>/`에 새 DB·출력 파일·평가 로그(`run.jsonl`, 시연용은 `demo.jsonl`)가 생깁니다. 서버를 다시 켜면 처음 상태로 시작합니다.
- `static/index.html`을 서버 없이 파일로 열면 예시 데이터로 화면만 볼 수 있습니다.

### 심사위원 재현 방법 (윈도우 기준)

1. `.env.example`을 `.env`로 복사하고 `ANTHROPIC_API_KEY`를 넣습니다. (LangSmith 키는 없어도 됩니다)
2. **`start.bat`** 더블클릭: 러비 서버가 켜지고 브라우저에 앱이 열립니다.
3. **`send_event.bat`** 더블클릭 → 이벤트 ID 입력 (예: `E02`, 전체는 `--all`): "새 공고가 올라왔다"는 패킷이 서버로 갑니다.
4. 러비가 백그라운드에서 판단하고, 잘 맞을 때만 앱에 배너가 뜹니다. 맞지 않는 공고는 러비's Diary > 추천 기록에만 남습니다.

패킷은 실제 서비스에서 공고 수집기가 보낼 신호를 대신합니다. 같은 요청을 직접 보내도 됩니다.

```bash
curl -X POST http://localhost:8000/api/events -H "Content-Type: application/json" -d "{\"event_id\": \"E02\"}"
```

### 공고 패킷 보내기 (시연 추천 방식)

서버를 켠 상태에서 다른 터미널로 이벤트를 보내면, 러비가 백그라운드에서 혼자 판단합니다. 앱에는 **잘 맞는다고 판단했을 때만** 배너가 뜨고, 맞지 않으면 조용히 추천 기록에만 남습니다.

```bash
python send_event.py --list        # 보낼 수 있는 이벤트
python send_event.py E02           # 하나
python send_event.py --all         # 채점용 E01~E12를 순서대로
python send_event.py --demo        # 시연용 D01~D06
```

배너는 앱에서 보고 있는 사용자(A/B/C)의 이벤트일 때만 뜹니다. 사용자는 마이페이지 > 시연 도구(시연용)에서 바꿉니다. 처음 상태로 되돌리려면 서버(start.bat)를 껐다 켜면 됩니다.

### 2. 터미널에서 이벤트 재생

```bash
python events.py              # 채점용 E01~E12, 승인 요청은 터미널에서 y/n
python events.py --auto       # 승인 요청 자동 선택 (E10만 거절)
python events.py --demo       # 시연용 이벤트(data/demo_events.json)까지
python evaluate.py logs/run.jsonl
```

### 3. 테스트

```bash
python -m pytest tests -q                 # 오프라인 테스트 (API 키 불필요)
python tests/run_scenarios.py E02 E03     # 실제 모델로 일부 시나리오
```

## 이벤트

| 종류 | 러비의 행동 |
| --- | --- |
| `NEW_OPPORTUNITY` | 새 공고 적합성 판단, 맞으면 자기소개서 초안 제안 |
| `DUPLICATE_EVENT` | 이미 처리한 공고면 알리지 않음 |
| `USER_PROFILE_UPDATED` | 바뀐 스펙으로 다시 판단 |
| `SKILL_GAP_DETECTED` | 부족한 역량 학습 계획 제안 |
| `DEADLINE_APPROACHING` | 남은 할 일을 날짜별 준비 일정으로 제안 |
| `APPLICATION_RESULT` | 결과를 바탕으로 다음 전략 제안 |
| `PLAN_OVERDUE` | 밀린 준비 단계를 제출일 안에서 다시 배치하도록 제안 |

`data/events.json`과 `data/expectations.json`은 채점 기준이라 수정하지 않습니다. 시연용 이벤트는 `data/demo_events.json`에 둡니다.
