# 러비

채용 공고 이벤트를 판단해 맞을 때만 알리고, 승인받은 일만 저장하는 에이전트. FastAPI + PostgreSQL + LangGraph 워커 + Next.js.

- 전체 실행: `docker compose up --build` → http://localhost:3000
- 백엔드 검사(`backend/`): `ruff check . && ruff format --check . && pytest -q && python -m evals.replay`. DB `lovvy_test`가 필요하다. `evals.replay`는 `DATABASE_URL`의 DB를 비우므로 `_test`나 `_eval`로 끝나는 DB만 받는다.
- 프론트 검사(`frontend/`): `npm run lint && npm run typecheck && npm test && npm run build`
- 화면 테스트: 앱을 띄운 뒤 `npm run e2e`. 데모 상태를 초기화한다.

## 규칙
- 업무 데이터를 바꾸는 코드는 `app/approvals.py`의 `_save`에만 둔다. 새 저장 표에는 `approval_id`를 필수로 넣는다.
- 쓰기 도구를 더하면 `models.WRITE_TOOLS`, `approvals.validate`·`preview`·`_save`, `agent/tools.py`, `tests/test_boundaries.py`를 함께 고친다.
- 도구는 `agent/tools.py`에서 실행의 사용자에게 묶는다. 모델이 준 `user_id`를 믿지 않는다.
- 모델 호출은 `agent/trace.py`의 `Supervisor`를 지난다. 비용 기록과 상한이 여기에 걸려 있다.
- `app/`에서 `agent`, LangChain을 import하지 않는다. API 이미지에는 그 의존성이 없다.
- `data/expectations.json`은 채점 기준이다. 고치지 않고, 프롬프트에 넣지도 않는다.
- `evals/baseline.json`은 좋아졌을 때만 갱신한다.
- API 스키마를 바꾸면 `PYTHONPATH=. python scripts/export_openapi.py > ../frontend/openapi.json` 뒤에 `npm run gen:api`.
- 모델(표)을 바꾸면 `alembic revision --autogenerate`로 마이그레이션을 만든다. 체크포인트 표는 `langgraph` 스키마에 있고 라이브러리가 관리한다.
- 화면을 고치기 전에 docs/decisions.md 9번을 읽는다. 초록은 "맞음"과 저장 버튼, 분홍은 "답이 필요함"에만 쓴다.
- 우체국 그림은 `components/Scene.tsx`로만 넣고, 장면의 뜻에 맞는 자리에 쓴다. 옅은 색 상자에 토끼를 얹은 배너를 새로 만들지 않는다. 그림 위 글자는 대비 4.5:1을 넘긴다.
