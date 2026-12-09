"""Acceptance tests for T-021a: provider requests carry the app's own User-Agent."""

import json
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from app.providers import USER_AGENT, urllib_transport


@pytest.fixture
def server():
    """A local HTTP server that records the headers and body of each request."""
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            received.append({"headers": dict(self.headers), "body": self.rfile.read(length)})
            payload = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}", received
    httpd.shutdown()
    httpd.server_close()


def test_a_request_leaves_with_the_app_user_agent(server):
    url, received = server

    response = urllib_transport(
        f"{url}/chat/completions", {"Authorization": "Bearer test-key"}, {"model": "m"}, 5
    )

    assert response.status == 200
    assert received[0]["headers"]["User-Agent"] == "crosscheck/0.1.0"
    assert received[0]["headers"]["Authorization"] == "Bearer test-key"
    assert json.loads(received[0]["body"]) == {"model": "m"}


def test_the_user_agent_is_never_urllib_default(server):
    url, received = server

    urllib_transport(f"{url}/embeddings", {}, {"input": ["Qual o horário da clínica?"]}, 5)

    assert not received[0]["headers"]["User-Agent"].startswith("Python-urllib")


def test_the_user_agent_matches_the_package_version():
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8"))

    assert USER_AGENT == f"crosscheck/{pyproject['project']['version']}"
