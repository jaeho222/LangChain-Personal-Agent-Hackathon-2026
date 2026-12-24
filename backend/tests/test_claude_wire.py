"""실제 ChatAnthropic이 보내고 받는 HTTP를 가짜 서버로 확인한다. 모델의 판단 품질은 여기서 재지 않는다."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import event, final, steps

from agent.tools import ALLOWED
from agent.worker import Worker
from app import runs

THINKING = {"type": "thinking", "thinking": "프로필부터 본다", "signature": "sig"}


@pytest.fixture
def anthropic(monkeypatch):
    received = []
    answers = [
        [THINKING, {"type": "tool_use", "id": "toolu_1", "name": "get_user_profile", "input": {"user_id": "U01"}}],
        [{"type": "text", "text": final("SILENT").content}],
    ]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            content = answers[len(received) - 1]
            usage = {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 900}
            body = {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": received[-1]["model"],
                "content": content,
                "stop_reason": "tool_use" if content[-1]["type"] == "tool_use" else "end_turn",
                "stop_sequence": None,
                "usage": {**usage, "cache_creation_input_tokens": 0},
            }
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    yield received
    server.shutdown()


def test_request_and_cost(session, checkpointer, settings, anthropic):
    run, _ = runs.enqueue(session, **event())
    Worker(checkpointer, settings).work_once()
    session.refresh(run)
    assert run.status == "done" and run.engine == "claude-sonnet-5-6"
    first, second = anthropic
    assert first["model"] == "claude-sonnet-5-6" and first["max_tokens"] == settings.max_output_tokens
    assert {t["name"] for t in first["tools"]} == ALLOWED
    # 승인 번호를 잇는 tool_call_id는 모델이 채우는 인자가 아니다.
    assert all("tool_call_id" not in t["input_schema"]["properties"] for t in first["tools"])
    assert "cache_control" in json.dumps(first)
    assert THINKING in second["messages"][1]["content"]
    models = steps(session, run.id, "model")
    assert [m.input_tokens for m in models] == [1000, 1000]
    assert float(models[0].cost_usd) == pytest.approx((100 * 2 + 900 * 0.1 + 50 * 10) / 1e6)
