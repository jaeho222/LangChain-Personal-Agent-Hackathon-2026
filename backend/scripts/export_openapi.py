"""프론트 타입 생성용 OpenAPI 문서를 표준 출력으로 내보낸다."""

import json

from app.main import app

print(json.dumps(app.openapi(), ensure_ascii=False, indent=2))
