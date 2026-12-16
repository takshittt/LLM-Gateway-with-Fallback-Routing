import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.budget import get_spend
from app.config import Settings, get_settings
from app.deps import get_current_team, get_http_client
from app.main import app
from app.teams import Team

GATEWAY_KEY = "sk-gateway-test"
UPSTREAM_URL = "https://upstream.test/v1"
FAKE_TEAM = Team(id="test", name="Test Team", key_hashes=[])

REQUEST_BODY = {
    "model": "gpt-4o-mini",
    "messages": [{"role": "user", "content": "Say hi"}],
}

FAKE_COMPLETION = {
    "id": "chatcmpl-123",
    "object": "chat.completion",
    "model": "gpt-4o-mini",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "hi"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
}


def fake_settings() -> Settings:
    # Fake key + fake URL, so tests never need a real .env
    return Settings(openai_api_key=GATEWAY_KEY, openai_base_url=UPSTREAM_URL)


@pytest.fixture
def make_client():
    """Build a TestClient whose 'OpenAI' is the handler function you pass in."""

    def _make(handler):
        fake_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        app.dependency_overrides[get_http_client] = lambda: fake_http
        app.dependency_overrides[get_settings] = fake_settings
        # Skip the real key check here: test_auth.py tests it
        app.dependency_overrides[get_current_team] = lambda: FAKE_TEAM
        return TestClient(app)

    yield _make
    app.dependency_overrides.clear()  # clean up so other tests aren't affected


# 1. Happy path
def test_returns_upstream_body_unchanged(make_client):
    def handler(request):
        return httpx.Response(200, json=FAKE_COMPLETION)

    client = make_client(handler)
    resp = client.post("/v1/chat/completions", json=REQUEST_BODY)

    assert resp.status_code == 200
    assert resp.json() == FAKE_COMPLETION


# 2. Gateway's key is sent, user's key is not
def test_sends_gateway_key_not_user_key(make_client):
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=FAKE_COMPLETION)

    client = make_client(handler)
    client.post(
        "/v1/chat/completions",
        json=REQUEST_BODY,
        headers={"Authorization": "Bearer user-secret"},
    )

    assert seen["auth"] == f"Bearer {GATEWAY_KEY}"
    assert seen["url"] == f"{UPSTREAM_URL}/chat/completions"
    assert seen["body"] == REQUEST_BODY


# 3. Upstream errors pass through unchanged
def test_upstream_429_passes_through(make_client):
    err = {"error": {"message": "Rate limit reached", "type": "rate_limit_error"}}

    def handler(request):
        return httpx.Response(429, json=err)

    client = make_client(handler)
    resp = client.post("/v1/chat/completions", json=REQUEST_BODY)

    assert resp.status_code == 429
    assert resp.json() == err


# 4. Timeout → 504
def test_upstream_timeout_returns_504(make_client):
    def handler(request):
        raise httpx.ReadTimeout("timed out", request=request)

    client = make_client(handler)
    resp = client.post("/v1/chat/completions", json=REQUEST_BODY)

    assert resp.status_code == 504
    assert resp.json()["error"]["type"] == "upstream_timeout"


# 5. Can't connect → 502
def test_upstream_unreachable_returns_502(make_client):
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    client = make_client(handler)
    resp = client.post("/v1/chat/completions", json=REQUEST_BODY)

    assert resp.status_code == 502
    assert resp.json()["error"]["type"] == "upstream_unavailable"


# 6. stream: true → 400, and OpenAI is never called
def test_stream_rejected_without_calling_upstream(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=FAKE_COMPLETION)

    client = make_client(handler)
    resp = client.post("/v1/chat/completions", json={**REQUEST_BODY, "stream": True})

    assert resp.status_code == 400
    assert calls == []  # upstream was never hit


# 7. Bad JSON → 400
def test_invalid_json_returns_400(make_client):
    def handler(request):
        return httpx.Response(200, json=FAKE_COMPLETION)

    client = make_client(handler)
    resp = client.post(
        "/v1/chat/completions",
        content="this is not json",
        headers={"Content-Type": "application/json"},
    )

    assert resp.status_code == 400

# 8. Tokens used up -> the next request gets 429, and OpenAI is not called
def test_token_limit_blocks_next_request(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={**FAKE_COMPLETION, "usage": {"total_tokens": 20_000}})

    client = make_client(handler)
    first = client.post("/v1/chat/completions", json=REQUEST_BODY)
    second = client.post("/v1/chat/completions", json=REQUEST_BODY)

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["message"].startswith("Token limit")
    assert len(calls) == 1


# 9. Unknown model -> 400, and OpenAI is not called
def test_unknown_model_is_blocked(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=FAKE_COMPLETION)

    client = make_client(handler)
    resp = client.post("/v1/chat/completions", json={**REQUEST_BODY, "model": "made-up-model"})

    assert resp.status_code == 400
    assert calls == []


# 10. The cost is saved after the reply
def test_cost_is_saved(make_client, fake_redis):
    def handler(request):
        return httpx.Response(200, json=FAKE_COMPLETION)

    client = make_client(handler)
    client.post("/v1/chat/completions", json=REQUEST_BODY)

    # 5 * 0.15 + 1 * 0.60 = 1.35, rounded up to 2
    assert asyncio.run(get_spend(fake_redis, "test")) == 2


# 11. Budget used up -> the next request gets 402, and OpenAI is not called
def test_budget_blocks_next_request(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        usage = {"prompt_tokens": 0, "completion_tokens": 20_000_000, "total_tokens": 6}  # costs $12
        return httpx.Response(200, json={**FAKE_COMPLETION, "usage": usage})

    client = make_client(handler)
    first = client.post("/v1/chat/completions", json=REQUEST_BODY)
    second = client.post("/v1/chat/completions", json=REQUEST_BODY)

    assert first.status_code == 200
    assert second.status_code == 402
    assert len(calls) == 1


# 12. The call fails -> all the held money goes back
def test_failed_call_costs_nothing(make_client, fake_redis):
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    client = make_client(handler)
    client.post("/v1/chat/completions", json=REQUEST_BODY)

    assert asyncio.run(get_spend(fake_redis, "test")) == 0
