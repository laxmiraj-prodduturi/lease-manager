"""Production hardening: the app refuses unsafe settings, signup can be
invite-only, and login/assistant calls are rate limited.
"""
import pytest
from httpx import ASGITransport, AsyncClient

from app import startup_checks
from app.config import settings
from app.main import app


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def test_a_short_or_missing_login_secret_stops_startup(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "")
    with pytest.raises(startup_checks.UnsafeConfiguration, match="JWT_SECRET"):
        startup_checks.check()
    monkeypatch.setattr(settings, "jwt_secret", "x" * 64)
    startup_checks.check()  # fine in development


def test_production_needs_secure_cookies_and_a_real_origin(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "x" * 64)
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "cors_origin", "http://127.0.0.1:5180")
    problems = startup_checks.problems()
    assert any("COOKIE_SECURE" in p for p in problems) and any("CORS_ORIGIN" in p for p in problems)

    monkeypatch.setattr(settings, "cookie_secure", True)
    monkeypatch.setattr(settings, "cors_origin", "https://leases.example.com")
    assert startup_checks.problems() == []
    assert any("SIGNWELL_TEST_MODE" in w for w in startup_checks.warnings()) or not settings.signwell_test_mode


async def test_signup_checks_its_fields(client):
    weak = await client.post("/api/auth/signup", json={"email": "a@example.com", "password": "short", "name": "A"})
    assert weak.status_code == 422
    bad_email = await client.post("/api/auth/signup", json={"email": "nope", "password": "long-enough-pw", "name": "A"})
    assert bad_email.status_code == 422


async def test_signup_is_invite_only_in_production(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "signup_allowlist", "")
    closed = await client.post("/api/auth/signup", json={"email": "x@example.com", "password": "long-enough-pw", "name": "X"})
    assert closed.status_code == 403 and "invitation" in closed.json()["detail"]

    monkeypatch.setattr(settings, "signup_allowlist", "Invited@Example.com, other@example.com")
    stranger = await client.post("/api/auth/signup", json={"email": "x@example.com", "password": "long-enough-pw", "name": "X"})
    assert stranger.status_code == 403
    invited = await client.post("/api/auth/signup", json={"email": "invited@example.com", "password": "long-enough-pw", "name": "Inv"})
    assert invited.status_code == 200 and "session" in invited.cookies


async def test_login_is_rate_limited(client):
    for _ in range(10):
        wrong = await client.post("/api/auth/login", json={"email": "who@example.com", "password": "guess"})
        assert wrong.status_code == 401
    blocked = await client.post("/api/auth/login", json={"email": "who@example.com", "password": "guess"})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0


async def test_assistant_messages_are_rate_limited(owner, monkeypatch):
    from app.agents import runtime
    from app.dependencies import get_current_owner_id

    async def start_run(owner_id, session_id, message, file_ids=None):
        return {"run_id": "run-x", "status": "queued"}

    monkeypatch.setattr(runtime, "start_run", start_run)
    app.dependency_overrides[get_current_owner_id] = lambda: owner
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            body = {"session_id": "session-rate-1", "message": "hi"}
            codes = [(await c.post("/api/agent/runs", json=body)).status_code for _ in range(41)]
    finally:
        app.dependency_overrides.clear()
    assert codes[:40] == [200] * 40 and codes[40] == 429


def test_serves_the_built_frontend_beside_the_api(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.main import mount_frontend

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>app</html>")
    (tmp_path / "assets" / "app-1a2b.js").write_text("console.log(1)")
    (tmp_path.parent / "secret.txt").write_text("nope")
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    mount_frontend(app, str(tmp_path))
    client = TestClient(app)

    assert client.get("/api/health").json() == {"status": "ok"}
    asset = client.get("/assets/app-1a2b.js")
    assert asset.text == "console.log(1)" and "immutable" in asset.headers["cache-control"]
    # Unknown pages get the app, which picks the page itself.
    assert client.get("/").text == "<html>app</html>"
    assert client.get("/properties/abc").text == "<html>app</html>"
    # Unknown API paths stay 404s, and nothing outside dist is reachable.
    assert client.get("/api/nope").status_code == 404
    assert "nope" not in client.get("/../secret.txt").text
    assert "nope" not in client.get("/%2e%2e/secret.txt").text
