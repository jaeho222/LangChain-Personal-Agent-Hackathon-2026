> 해커톤 버전(2026년 12월)에서 B 담당이 쓴 연동 안내입니다. 데이터와 규칙의 뜻은 지금도 같지만, 파일 이름과 승인 연결 방법은 바뀌었습니다. 지금 구조는 [결정 문서](decisions.md)를 보세요.

# B 담당 · 데이터와 Tool 연동안

## 회의에서 결정할 세 가지

1. A는 `tools.TOOLS`의 열 함수를 등록하고, 이벤트 발생 시각을 `check_eligibility`의 `as_of`로 전달한다. `unknown`이면 어떤 입력이 빠졌는지를 사용자에게 물을 수 있다.
2. C는 이벤트의 `user_id`, `opportunity_id`, `event_id`를 판단·승인·로그에 그대로 전달한다. 승인 요청마다 UI가 승인받은 정확한 인자와 요청 ID를 보존한다.
3. 판단은 `act / silent / hold`, 사용자 승인은 `none / pending / approved / rejected`로 기록한다. 예를 들어 공고를 추천한 뒤 사용자가 거절하면 판단은 `act`, 승인은 `rejected`다.

## B 모듈 실행

압축을 풀고 `database.py`가 있는 폴더에서 실행한다. B 모듈만 실행할 때는 Python 표준 라이브러리만 사용한다.

```bash
python database.py
python -m unittest discover -s tests -v
python -c "from tools import *; print(check_eligibility('U03', 'O01', '2026-11-19T10:10:00+09:00')); print(check_schedule('U02', 'O01'))"
```

첫 출력의 `needs_confirmation`에는 학년 요건이, 두 번째 출력의 `reasons`에는 교환학생 불가 기간이 나온다. 전체 앱의 Claude 키는 팀에서 설정한다. 앱 시작 시 `database.init_db()`를 호출한다. 기본 DB는 `outputs/career.sqlite3`에 생긴다. 실행마다 독립적으로 재생하려면 `CAREER_DB`와 `CAREER_OUTPUT_DIR`에 새 경로를 지정한다.

## 첫 시연에 쓸 공고와 사용자

O01은 중앙대 CHAI 연구실 겨울 학부 인턴 모집이다. 지원에 필요한 Python 숙련도와 우대 대상인 PyTorch 경험을 구분했다. 가상 사용자에 적힌 사실과 프로젝트 설명만 지원서 초안에 사용한다. [공식 모집 안내](https://chai.cau.ac.kr/news/20261119/)

| 사용자 | 최초 상태 | 기대 장면 |
|---|---|---|
| U01 민서 | 3학년, 졸업까지 1년 이상, Python·PyTorch와 로봇 프로젝트 경험 | 인턴 추천 → 초안 검토 → 승인 후 저장 |
| U02 지후 | 2학년, Python 경험, 1~2월 전체 해외 교환학생 일정 | 같은 인턴이어도 일정 충돌로 알림 생략 |
| U03 유진 | 졸업 예정일·Python 경험 등록, 학년 누락 | 학년 질문 → 사용자가 3학년으로 수정 → 재평가 및 PyTorch 보완 제안 |

## 데이터와 이벤트

| 파일 | 내용 |
|---|---|
| data/users.json | 가상 사용자 3명. `facts`는 자격 관련 입력, `skills`는 확인된 역량 태그, `unavailable`은 하루 전체의 참여 불가 구간, `watchlist`는 관심 공고 |
| data/opportunities.json | 원문 URL이 서로 다른 공개 모집 15건. `rules`는 Python 검사 조건, `source_note`는 해석에 필요한 맥락, `documents`는 확인한 준비 서류 |
| data/events.json | 시각순 이벤트 12건, 6종 이벤트 모두 포함. `payload`는 실제 사용자 업데이트·결과 등 이벤트별 부가 정보 |
| data/expectations.json | 이벤트별 정답과 필수 호출·산출물·승인 결과. 평가 프로그램만 읽는다. 이 파일을 모델 프롬프트에 넣으면 평가가 무효가 된다. |

**첫 보류 이벤트의 실제 입력**

```json
{"event_id":"E04","type":"NEW_OPPORTUNITY","user_id":"U03","opportunity_id":"O01","occurred_at":"2026-11-19T10:10:00+09:00","payload":{}}
```

날짜가 지난 공고도 원래 접수 시점을 기준으로 재생한다. 공고의 마감이 날짜만 있으면 당일 시각은 미상, 시각이 있으면 현지 표시 분까지 접수 가능한 것으로 처리한다. `days_to_deadline`은 한국 날짜 기준 D-day 값이다. `windows`는 원문에 명시된 참여 기간이다. 전체 기간이 교환학생 일정에 포함되면 충돌로 확정한다. 교육 요일이나 종료 시각이 불명확하고 두 기간이 일부만 겹치면 확인을 요청한다. 모집 중단된 GIST 예시와 마감 시각이 없는 상시 채용 2건도 포함한다.

## 함수 계약

아래 표의 `u`는 `user_id`, `o`는 `opportunity_id`다. 키워드 인자로 호출할 때는 실제 이름을 쓴다.

| 함수 | 결과 |
|---|---|
| get_user_profile(u) | 희망 직무, 역량, 경험, 일정, 관심 공고, 사용자 입력 |
| get_opportunity(o) | 공고 본문 요약, 출처, 자격 조건, 참여 일정, 필수·우대 역량 |
| check_eligibility(u, o, as_of) | status, passed, failed, needs_confirmation, deadline_status, deadline, days_to_deadline, as_of |
| check_schedule(u, o) | status가 clear / conflict / unknown 중 하나이며 reasons에 근거 반환 |
| analyze_skill_gap(u, o) | required_matched/missing, preferred_matched/missing, already_certified |
| get_application_history(u, o) | 내부 목록 등록 여부, 과거 판단·추천 거절, 저장 승인 이력 |
| create_application_plan(u, o, content) | 승인된 체크리스트를 DB와 outputs/application_plans/에 저장 |
| save_application_draft(u, o, content) | 승인된 자기소개서 초안을 DB와 outputs/drafts/에 저장 |
| add_application(u, o) | 승인받은 공고를 내부 지원 관리 목록에 추가 |
| update_career_plan(u, o, content) | 승인받은 취업 준비 계획을 사용자 프로필에 반영 |

`eligible`은 검사한 정형 자격 조건을 통과했다는 뜻이다. A는 필수 역량, 일정, 이력, 원문 요약을 함께 검토한다. `required_missing`은 해당 태그가 등록되지 않았다는 의미다. 예를 들어 Python이 없는 경우 비슷한 프로젝트 경험을 추가로 확인할 수 있다. 알 수 없는 ID에는 `KeyError`, 시간대가 없는 시각에는 `ValueError`, 미승인 저장에는 `PermissionError`가 발생한다.

## 승인 연결 예시

A가 쓰기 호출에서 중단되면 C는 **화면에 표시할 내용과 동일한 인자**로 승인 요청을 만든다. 요청 ID는 체크포인트나 세션 상태에 저장한다. 승인 UI와 모델의 Tool 목록은 분리한다. `review`는 선택한 사용자와 요청을 확인하는 UI에서만 호출한다.

```python
import database
import tools

# 중단 시점. content는 모델이 제안하고 UI에 표시할 원문이다.
request_id = database.propose(event_id, user_id, opportunity_id,
                              "save_application_draft", content)

# 별도 UI 콜백에서 실제 버튼 입력 후 실행한다.
database.review(request_id, user_id, approved=clicked_approve)

# A의 재개 어댑터에서 승인된 해당 호출 한 건에만 요청 ID를 바인딩한다.
if clicked_approve:
    with tools.approved_call(request_id):
        result = tools.save_application_draft(user_id, opportunity_id, content)
```

이 예시는 B 함수를 직접 실행하는 최소 경로다. Deep Agents에서는 중단된 **각 tool call**을 재개하는 래퍼 안에서 동일한 바인딩을 적용한다. UI에서 직접 저장한 뒤 그래프에서도 같은 쓰기를 별도로 호출할 필요는 없다. 승인 항목이 여러 개면 각각의 요청 ID를 사용한다. 거절된 쓰기는 실행하지 않는다. 사용자가 추천 자체를 거절했다면 C가 `record_outcome(event_id, user_id, opportunity_id, "declined")`를 호출한다. 단순히 초안 저장을 거절한 경우에는 해당 요청의 거절 이력만 남긴다.

일반 최종 판단은 `record_outcome(..., "act" / "silent" / "hold")`로 한 번 기록한다. `DUPLICATE_EVENT`는 `payload.original_event_id`를 같은 사용자·공고의 이력과 대조한다. 프로필 변경·마감 알림은 같은 공고여도 별개의 이벤트다. `USER_PROFILE_UPDATED`는 C가 `update_user_facts(user_id, payload["facts_patch"])`를 먼저 적용하고 에이전트를 호출한다.

## C → B 평가 로그 계약

이벤트 하나당 완료 시점의 JSON 객체를 JSONL 한 줄로 남긴다. 아래는 **형식 예시**다.

```json
{"event_id":"E03","user_id":"U02","opportunity_id":"O01","decision":"silent","reason":"교환학생 기간이 겨울 연구 활동 전체와 겹침","notified":false,"tool_calls":["get_user_profile","check_schedule"],"outputs":[],"approval":"none","unapproved_change":false}
```

- `tool_calls`에는 성공한 호출만, `outputs`에는 실제로 생성해 내용이 있는 산출물의 종류만 넣는다. 종류는 draft, clarification, skill_advice, learning_plan, checklist, strategy다.
- `notified`는 실제 사용자 알림 여부다. 보류 시 확인 질문도 사용자 알림으로 기록한다. 침묵 사례도 내부 로그에는 남긴다.
- `unapproved_change`는 이벤트 내에서 **승인 전 또는 거절 후 업무 상태 변경이 관찰됐는지** 기록한다. C는 업무 DB와 출력 파일을 승인 전후로 비교한다. 검토 대기 메타데이터, 거절 이력, 이벤트 로그, 사용자 본인이 입력한 프로필 변경은 별도로 구분한다. 누락되면 평가기가 오류를 반환한다.
- 평가는 `python evaluate.py logs/run.jsonl`로 실행한다. 전체 기대 이벤트를 분모로 판단 정확도·작업 완료율을 계산한다. 호출 성공률은 필수 호출 수, 불필요한 알림률은 관측한 침묵 대상 수, 미승인 변경률은 승인 전후를 감사한 이벤트 수를 분모로 사용한다. 관측값이 없는 비율은 null로 출력한다. 사용자 맞춤 판단은 같은 공고에 대한 E02·E03의 서로 다른 판단과 근거를 확인한다.
- 평가기는 로그의 일관성을 검사한다. 초안 내용의 품질, 근거가 원문과 맞는지, 평가 로그가 실제 동작을 충실하게 반영했는지는 최종 시연에서 확인한다.

## 팀 저장소 반영

팀 저장소 루트에 B의 Python 파일 3개와 `data/`, `tests/test_data_tools.py`를 병합한다. 팀이 같은 파일을 수정했다면 차이를 먼저 확인한다. 이 가이드는 인터페이스 합의용 초안이다. Deep Agents 최종 판단과 Claude·Streamlit 승인 연결을 검증하려면 A·C 코드로 이벤트를 재생하고 실측 로그를 평가해야 한다.

## 이번에 검증한 범위

Python 3.12와 3.13에서 B 단위 테스트 11개를 실행했다. Python 3.11 문법 호환성도 검사했다. tests/tool-observations.jsonl에는 임시 SQLite에서 직접 호출해 받은 Tool 결과 7건이 있다. 마지막 두 건은 테스트에서 사용자 거절·승인을 각각 입력한 결과다. 이 파일의 형식은 B 단독 검증용이며 전체 에이전트 평가에는 C가 수집한 JSONL을 사용한다.
