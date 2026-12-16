import asyncio

from app.budget import add_spend, get_spend


def test_new_team_has_spent_nothing(fake_redis):
    assert asyncio.run(get_spend(fake_redis, "search")) == 0


def test_costs_are_added_up(fake_redis):
    async def run():
        await add_spend(fake_redis, "search", 450)
        await add_spend(fake_redis, "search", 50)
        return await get_spend(fake_redis, "search")

    assert asyncio.run(run()) == 500


def test_teams_do_not_share_spending(fake_redis):
    async def run():
        await add_spend(fake_redis, "search", 450)
        return await get_spend(fake_redis, "support")

    assert asyncio.run(run()) == 0