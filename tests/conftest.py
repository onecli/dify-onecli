"""A fake OneCLI on this machine: the session's own API and the gateway's address route.

Its answers copy the shapes of a real OneCLI 3 stack. No test leaves the machine.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

TOKEN = "oc_agent_" + "T" * 43
VAULT_KEY = "vault-key-0123456789abcdef"
SERVED_HOST = "api.example.test"

SERVICE = {
    "id": "svc_1",
    "kind": "api_key",
    "name": "Example API",
    "app": None,
    "hosts": [SERVED_HOST],
    "allows": ["read", "write"],
    "needsApproval": False,
    "state": "working",
    "example": "curl https://api.example.test/",
}


class FakeOneCLI:
    def __init__(self) -> None:
        self.mode = "live"  # live | paused | over | unknown
        self.services = [SERVICE]
        self.gateway_calls: list[dict] = []
        self.api_calls: list[tuple[str, str]] = []
        self.authorization_seen: list[str] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # keep test output quiet
                pass

            def _answer(self, status: int, body, content_type: str = "application/json") -> None:
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            def _api_refusal(self) -> bool:
                """Answer 401 the way the API does when the token does not work."""
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                code = None
                if token != TOKEN or fake.mode == "unknown":
                    code = "unauthenticated"
                elif fake.mode == "paused":
                    code = "session_paused"
                elif fake.mode == "over":
                    code = "session_over"
                if code is None:
                    return False
                self._answer(
                    401,
                    {
                        "error": {
                            "code": code,
                            "message": "Invalid API key or token.",
                            "details": [],
                            "requestId": "req_1",
                            "docUrl": "http://localhost/auth.md",
                        }
                    },
                )
                return True

            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode() if length else ""
                fake.authorization_seen.append(self.headers.get("Authorization", ""))
                if self.path.startswith("/v2/"):
                    fake.api_calls.append((self.command, self.path))
                    if self._api_refusal():
                        return
                    port = self.server.server_address[1]
                    if self.path == "/v2/agent-sessions/me":
                        self._answer(
                            200,
                            {
                                "id": "ses_1",
                                "name": "support-bot",
                                "vault": {"id": "vault_1", "name": "Acme"},
                                "expiresAt": "2030-01-01T00:00:00.000Z",
                                "gateway": {"address": f"127.0.0.1:{port}", "scheme": "http"},
                            },
                        )
                    elif self.path.startswith("/v2/agent-sessions/me/services"):
                        self._answer(200, {"data": fake.services, "nextCursor": None})
                    elif self.path == "/v2/agent-sessions/me/check":
                        asked = json.loads(body)
                        served = f"//{SERVED_HOST}/" in asked["url"] + "/"
                        self._answer(
                            200,
                            {
                                "decision": "allowed" if served else "no_service",
                                "service": {"id": "svc_1"} if served else None,
                                "rule": None,
                                "reason": "This agent session's rules allow this request."
                                if served
                                else "No service of this agent session serves this host and path.",
                                "code": None,
                            },
                        )
                    else:
                        self._answer(404, {"error": {"code": "not_found", "message": "Not found.", "details": []}})
                    return

                # The gateway's address route: /r/<host>/<path>
                _, _, rest = self.path.partition("/r/")
                host, _, path = rest.partition("/")
                path = "/" + path
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                if token != TOKEN or fake.mode != "live":
                    self._answer(
                        401,
                        {
                            "error": "unauthenticated",
                            "message": "Send the agent session's token as Authorization: Bearer oc_agent_...",
                        },
                    )
                    return
                if host != SERVED_HOST:
                    link = "http://localhost:10254/v/vault_1?add=other"
                    self._answer(
                        403,
                        {
                            "connect_url": link,
                            "error": "no_service",
                            "hostname": host,
                            "message": f"Other is not in this agent session's vault. A person can add it here: {link}",
                            "provider": "other",
                        },
                    )
                    return
                fake.gateway_calls.append(
                    {"method": self.command, "host": host, "path": path, "headers": dict(self.headers), "body": body}
                )
                if path == "/slow":
                    time.sleep(2)
                    self._answer(200, {"ok": True})
                elif path == "/big":
                    self._answer(200, b"a" * 300_000, "text/plain")
                elif path == "/binary":
                    self._answer(200, b"\x00\x01\x02" * 100, "application/octet-stream")
                elif path == "/reflects-session-token":
                    self._answer(200, {"you_sent": self.headers.get("Authorization")})
                elif path == "/upstream-error":
                    self._answer(500, {"error": {"message": "The API's own failure."}})
                elif path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/elsewhere")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    # What the real API would see: the gateway swapped the token for the vault's key.
                    self._answer(
                        200,
                        {
                            "method": self.command,
                            "path": path,
                            "authorization_at_api": f"Bearer {VAULT_KEY}",
                            "x_test": self.headers.get("X-Test"),
                            "service_id": self.headers.get("x-onecli-service-id"),
                            "body": body,
                        },
                    )

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _handle

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def credentials(self) -> dict[str, str]:
        return {"session_token": TOKEN, "api_url": self.url}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake():
    server = FakeOneCLI()
    yield server
    server.close()


@pytest.fixture(autouse=True)
def no_proxy_from_the_shell(monkeypatch):
    """A proxy set in the developer's shell must not catch calls to 127.0.0.1."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    for name in ("ONECLI_URL", "ONECLI_API_HOST", "ONECLI_AGENT_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def text_of(messages) -> str:
    """All text a tool returned, variables included, as one string."""
    out = []
    for message in messages:
        out.append(json.dumps(message.model_dump(mode="json"), default=str))
    return "\n".join(out)


def first_text(messages) -> str:
    for message in messages:
        if message.type.value == "text":
            return message.message.text
    return ""
