import ast

from app.seed import DATA


def test_api_does_not_import_agent_dependencies():
    """API 이미지에는 에이전트 의존성이 없다. 실수로 불러오면 배포한 뒤에야 깨진다."""
    for path in (DATA.parent / "app").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                assert name.split(".")[0] not in {"agent", "langchain", "langchain_core", "langgraph", "deepagents"}, (
                    path
                )
