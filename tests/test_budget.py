import asyncio

from fakeredis import FakeAsyncRedis, FakeServer

from app.budget import budget_key, get_spend, reserve, settle

KEY = budget_key("search")


def test_new_team_has_spent_nothing(fake_redis):
    assert asyncio.run(get_spend(fake_redis, "search")) == 0


def test_settle_replaces_held_money_with_real_cost(fake_redis):
    async def run():
        held = await reserve(fake_redis, KEY, 600, 1000)
        await settle(fake_redis, KEY, held, 450)
        return await get_spend(fake_redis, "search")

    assert asyncio.run(run()) == 450


def test_teams_do_not_share_spending(fake_redis):
    async def run():
        await reserve(fake_redis, KEY, 450, 1000)
        return await get_spend(fake_redis, "support")

    assert asyncio.run(run()) == 0


def test_20_requests_at_once_cannot_go_over_budget(fake_redis):
    async def run():
        # budget is 1000 and each request needs 300, so only 3 fit
        return await asyncio.gather(*[reserve(fake_redis, KEY, 300, 1000) for _ in range(20)])

    results = asyncio.run(run())

    assert results.count(300) == 3
    assert results.count(None) == 17


def test_redis_down_lets_requests_through():
    server = FakeServer()
    server.connected = False  # pretend Redis is down
    redis = FakeAsyncRedis(server=server)

    assert asyncio.run(reserve(redis, KEY, 300, 1000)) == 0
