"""crAPI replay login against a tiny fake identity service: fresh account per
actor, the JWT lands in the target's tokens, and failures are explicit."""

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from app.pipeline.stage6_replay.auth import AuthSetupError, authenticate, crapi_tokens
from app.pipeline.stage6_replay.targets import ActorAuth, ReplayTarget


class _Identity:
    def __init__(self, *, login_works: bool) -> None:
        self.login_works = login_works
        self.users: dict[str, str] = {}


def _handler(state: _Identity) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def _send(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/identity/api/auth/signup":
                if data["email"] in state.users:
                    return self._send(403, {"message": "exists"})
                state.users[data["email"]] = data["password"]
                return self._send(200, {"message": "User registered successfully!"})
            if self.path == "/identity/api/auth/login":
                ok = state.login_works and state.users.get(data["email"]) == data["password"]
                if not ok:
                    return self._send(401, {"message": "bad credentials"})
                return self._send(200, {"token": f"jwt-for-{data['email']}", "type": "Bearer"})
            self._send(404, {})

    return Handler


@pytest.fixture
def identity(request: pytest.FixtureRequest) -> Iterator[tuple[str, _Identity]]:
    state = _Identity(login_works=getattr(request, "param", True))
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", state
    finally:
        server.shutdown()


def test_each_actor_gets_its_own_fresh_account(identity: tuple[str, _Identity]) -> None:
    url, state = identity
    tokens = asyncio.run(crapi_tokens(url, ("victim", "attacker")))
    assert set(tokens) == {"victim", "attacker"}
    assert all(t.startswith("Bearer jwt-for-alh-") for t in tokens.values())
    assert tokens["victim"] != tokens["attacker"]
    assert len(state.users) == 2


def test_authenticate_fills_tokens_for_crapi(identity: tuple[str, _Identity]) -> None:
    url, _ = identity
    target = ReplayTarget(base_url=url, auth=ActorAuth())
    authed = asyncio.run(authenticate("crapi", target))
    assert authed.auth.headers_for("attacker")["Authorization"].startswith("Bearer ")


def test_explicit_tokens_are_kept() -> None:
    target = ReplayTarget(base_url="http://unused", auth=ActorAuth(tokens={"victim": "Bearer x"}))
    assert asyncio.run(authenticate("crapi", target)) is target


def test_header_targets_are_untouched() -> None:
    target = ReplayTarget(base_url="http://unused", auth=ActorAuth(headers={"X-User": "{actor}"}))
    assert asyncio.run(authenticate("seeded-race", target)) is target


@pytest.mark.parametrize("identity", [False], indirect=True)
def test_login_failure_is_explicit(identity: tuple[str, _Identity]) -> None:
    url, _ = identity
    with pytest.raises(AuthSetupError, match="login for victim failed"):
        asyncio.run(crapi_tokens(url, ("victim",)))


def test_vampi_registers_and_logs_in_each_actor() -> None:
    from app.pipeline.stage6_replay.auth import vampi_tokens

    state: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def _send(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._send(200, {"message": "Database populated."})

        def do_POST(self) -> None:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/users/v1/register":
                state[data["username"]] = data["password"]
                return self._send(200, {"status": "success"})
            ok = state.get(data["username"]) == data["password"]
            self._send(200 if ok else 401, {"auth_token": f"jwt-{data['username']}"} if ok else {})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tokens = asyncio.run(
            vampi_tokens(f"http://127.0.0.1:{server.server_address[1]}", ("victim", "attacker"))
        )
    finally:
        server.shutdown()
    assert set(tokens) == {"victim", "attacker"}
    assert all(t.startswith("Bearer jwt-alh-") for t in tokens.values())
    assert len(state) == 2
