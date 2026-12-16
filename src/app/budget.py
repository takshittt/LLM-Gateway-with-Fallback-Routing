import logging
from datetime import datetime, timezone

from redis.asyncio import Redis
from redis.exceptions import ConnectionError, TimeoutError

logger = logging.getLogger(__name__)

KEEP_FOR_SECONDS = 60 * 24 * 60 * 60  # 60 days


def budget_key(team_id: str) -> str:
    month = datetime.now(timezone.utc).strftime("%Y-%m")  # like "2026-12"
    return f"budget:{team_id}:{month}"


# Check and add in ONE step, so two requests can't both take the last money
RESERVE_SCRIPT = """
local spent = tonumber(redis.call('GET', KEYS[1]) or '0')
local amount = tonumber(ARGV[1])
local budget = tonumber(ARGV[2])

if spent + amount > budget then
    return 0
end

redis.call('INCRBY', KEYS[1], amount)
redis.call('EXPIRE', KEYS[1], ARGV[3])
return 1
"""


async def reserve(redis: Redis, key: str, amount: int, budget: int) -> int | None:
    """Before OpenAI: hold money. Returns the amount held, or None if there isn't enough."""
    try:
        allowed = await redis.eval(RESERVE_SCRIPT, 1, key, amount, budget, KEEP_FOR_SECONDS)
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, skipping budget check for %s", key)
        return 0  # allowed, but nothing was held
    return amount if allowed == 1 else None


async def settle(redis: Redis, key: str, held: int, real_cost: int) -> None:
    """After OpenAI: replace the held amount with the real cost."""
    try:
        await redis.incrby(key, real_cost - held)
        await redis.expire(key, KEEP_FOR_SECONDS)
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, could not save cost %s for %s", real_cost, key)


async def get_spend(redis: Redis, team_id: str) -> int:
    """How much has the team spent this month, in micro-dollars?"""
    try:
        spent = await redis.get(budget_key(team_id))
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, could not read spending for team %s", team_id)
        return 0
    return int(spent or 0)
