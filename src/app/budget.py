import logging
from datetime import datetime, timezone

from redis.asyncio import Redis
from redis.exceptions import ConnectionError, TimeoutError

logger = logging.getLogger(__name__)

KEEP_FOR_SECONDS = 60 * 24 * 60 * 60  # 60 days


def budget_key(team_id: str) -> str:
    month = datetime.now(timezone.utc).strftime("%Y-%m")  # like "2026-12"
    return f"budget:{team_id}:{month}"


async def add_spend(redis: Redis, team_id: str, cost: int) -> None:
    """Add a request's cost (in micro-dollars) to this month's total."""
    key = budget_key(team_id)
    try:
        await redis.incrby(key, cost)
        await redis.expire(key, KEEP_FOR_SECONDS)
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, could not save cost %s for team %s", cost, team_id)


async def get_spend(redis: Redis, team_id: str) -> int:
    """How much has the team spent this month, in micro-dollars?"""
    try:
        spent = await redis.get(budget_key(team_id))
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, could not read spending for team %s", team_id)
        return 0
    return int(spent or 0)