import asyncio

from fakeredis import FakeAsyncRedis, FakeServer

from app.rate_limit import check_request_limit


def test_redis_down_lets_requests_through():
    server = FakeServer()
    server.connected = False  # pretend Redis is down
    redis = FakeAsyncRedis(server=server)

    result = asyncio.run(check_request_limit(redis, "test", 3))

    assert result == (True, 0)