import pytest
from fakeredis import FakeAsyncRedis

from app.deps import get_redis
from app.main import app


@pytest.fixture(autouse=True)
def fake_redis():
    redis = FakeAsyncRedis(decode_responses=True)
    app.dependency_overrides[get_redis] = lambda: redis
    yield redis
    app.dependency_overrides.pop(get_redis, None)