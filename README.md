# Career Agent — LangChain Personal Agent Hackathon 2026

사용자의 희망 직무·역량·일정·지원 이력을 바탕으로 맞는 기회를 스스로 골라내고, 지원 준비까지 해 주는 개인 맞춤형 취업 에이전트.

**공고 발생 → 사용자 정보 조회 → 적합성 판단 → 개입 여부 결정 → 지원 준비 → 사용자 승인 → 실행 및 기록**

## 브랜치

| 브랜치 | 담당 | 파일 |
| --- | --- | --- |
| `feature/agent` | A · AI Agent | `agent.py` `prompts.py` `approval.py` |
| `feature/data-tools` | B · 데이터 & Tool | `database.py` `tools.py` `evaluate.py` `data/` |
| `feature/ui-events` | C · UI & 이벤트 | `app.py` `events.py` `logger.py` `README.md` |

각자 자기 브랜치에서 작업하고, `main`으로 PR을 올려 합칩니다. 담당 파일 밖을 고칠 때는 미리 공유해 주세요.

## 실행 방법

```bash
pip install -r requirements.txt
cp .env.example .env   # API 키 입력
streamlit run app.py
```
