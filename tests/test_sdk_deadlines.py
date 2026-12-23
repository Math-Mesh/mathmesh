"""Actual loopback HTTP proves total request cancellation, not only socket inactivity limits."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time

import pytest

from mathmesh_sdk import AgentClient, MathMeshError


@contextmanager
def server(mode):
    observed = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            observed.append(self.headers.get("Authorization"))
            try:
                if mode == "headers":
                    time.sleep(0.8)
                if mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/secret")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                if mode == "drip":
                    for _ in range(100):
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(0.04)
                elif mode == "oversize":
                    self.wfile.write(b"x" * (1024 * 1024 + 2))
                else:
                    self.wfile.write(b'{"ok":true}')
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        yield "http://127.0.0.1:" + str(httpd.server_port), observed
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize("mode", ["headers", "drip"])
def test_deadline_terminates_slow_headers_and_progressing_body(mode):
    with server(mode) as (origin, _):
        client = AgentClient(origin, token="test-agent-token", timeout=0.3)
        start = time.monotonic()
        with pytest.raises(MathMeshError, match="deadline"):
            client.budget()
        assert time.monotonic() - start < 2


def test_real_transport_auth_and_redirect_refusal():
    with server("ok") as (origin, observed):
        assert AgentClient(origin, token="test-agent-token").budget() == {"ok": True}
        assert observed == ["Bearer test-agent-token"]
    with server("redirect") as (origin, observed):
        with pytest.raises(MathMeshError, match="302; no automatic retry"):
            AgentClient(origin, token="test-agent-token").budget()
        assert len(observed) == 1


def test_real_transport_response_limit_and_sanitized_errors():
    with server("oversize") as (origin, _):
        with pytest.raises(MathMeshError) as failure:
            AgentClient(origin, token="test-agent-token").budget()
        assert "test-agent-token" not in str(failure.value)
