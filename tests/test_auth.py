import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.deps import get_http_client
from app.main import app
from app.teams import Team, get_teams, hash_key

TEAM_KEY = "gw_test_key"
OPENAI_KEY = "sk-gateway-test"
URL = "/v1/chat/completions"
BODY = {"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "Say hi"}]}

client = TestClient(app)


@pytest.fixture
def openai_calls():
    """Use a fake OpenAI and one fake team. Returns the list of requests OpenAI received."""
    calls = []

    def fake_openai(request):
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    fake_http = httpx.AsyncClient(transport=httpx.MockTransport(fake_openai))
    team = Team(id="test", name="Test Team", key_hashes=[hash_key(TEAM_KEY)])

    app.dependency_overrides[get_http_client] = lambda: fake_http
    app.dependency_overrides[get_settings] = lambda: Settings(openai_api_key=OPENAI_KEY)
    app.dependency_overrides[get_teams] = lambda: {hash_key(TEAM_KEY): team}

    yield calls
    app.dependency_overrides.clear()


# 1. No key -> 401, and OpenAI is never called
def test_missing_key_returns_401(openai_calls):
    resp = client.post(URL, json=BODY)

    assert resp.status_code == 401
    assert openai_calls == []


# 2. Key sent without the word "Bearer" -> 401
def test_wrong_format_returns_401(openai_calls):
    resp = client.post(URL, json=BODY, headers={"Authorization": TEAM_KEY})

    assert resp.status_code == 401
    assert openai_calls == []


# 3. Key that belongs to no team -> 401
def test_unknown_key_returns_401(openai_calls):
    resp = client.post(URL, json=BODY, headers={"Authorization": "Bearer gw_wrong"})

    assert resp.status_code == 401
    assert openai_calls == []


# 4. Correct key -> works, and OpenAI gets OUR key, not the team's key
def test_valid_key_works(openai_calls):
    resp = client.post(URL, json=BODY, headers={"Authorization": f"Bearer {TEAM_KEY}"})

    assert resp.status_code == 200
    assert len(openai_calls) == 1
    assert openai_calls[0].headers["authorization"] == f"Bearer {OPENAI_KEY}"


# 5. Over the limit -> 429, and OpenAI is not called for the blocked request
def test_over_limit_returns_429(openai_calls):
    headers = {"Authorization": f"Bearer {TEAM_KEY}"}

    for _ in range(3):
        resp = client.post(URL, json=BODY, headers=headers)
        assert resp.status_code == 200

    resp = client.post(URL, json=BODY, headers=headers)

    assert resp.status_code == 429
    assert resp.headers["retry-after"] == "20"
    assert len(openai_calls) == 3