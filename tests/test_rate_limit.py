import asyncio

from fakeredis import FakeAsyncRedis, FakeServer

from app.rate_limit import check_request_limit, check_token_limit, use_tokens

def test_redis_down_lets_requests_through():
    server = FakeServer()
    server.connected = False  # pretend Redis is down
    redis = FakeAsyncRedis(server=server)

    result = asyncio.run(check_request_limit(redis, "test", 3))

    assert result == (True, 0)

def test_token_limit_blocks_after_tokens_are_used(fake_redis):
    async def run():
        before = await check_token_limit(fake_redis, "test", 60)
        await use_tokens(fake_redis, "test", 60, 100)  # 60 - 100 = -40
        after = await check_token_limit(fake_redis, "test", 60)
        return before, after

    before, after = asyncio.run(run())

    assert before == (True, 0)
    assert after == (False, 41)