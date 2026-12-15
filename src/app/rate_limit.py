import math
import logging

from redis.asyncio import Redis
from redis.exceptions import ConnectionError, TimeoutError

logger = logging.getLogger(__name__)

# Redis runs this whole script as ONE step, so no other request can jump in halfway
RATE_LIMIT_SCRIPT = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local refill_per_second = limit / 60

-- current time in seconds, from Redis's own clock
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000

-- read the saved values (a new team starts with its full limit)
local saved = redis.call('HMGET', key, 'requests_left', 'last_time')
local requests_left = tonumber(saved[1]) or limit
local last_time = tonumber(saved[2]) or now

-- add back requests for the time that passed, but never more than the limit
local seconds_passed = math.max(0, now - last_time)
requests_left = math.min(limit, requests_left + seconds_passed * refill_per_second)

-- allow the request if at least 1 is left
local allowed = 0
local retry_after = 0
if requests_left >= 1 then
    allowed = 1
    requests_left = requests_left - 1
else
    retry_after = (1 - requests_left) / refill_per_second
end

-- save the new values, and delete them after 2 minutes without requests
redis.call('HSET', key, 'requests_left', tostring(requests_left), 'last_time', string.format('%.6f', now))
redis.call('EXPIRE', key, 120)

return {allowed, tostring(retry_after)}
"""


async def check_request_limit(redis: Redis, team_id: str, limit: int) -> tuple[bool, int]:
    """Returns (allowed, seconds to wait before trying again)."""
    key = f"ratelimit:{team_id}:rpm"
    try:
        allowed, retry_after = await redis.eval(RATE_LIMIT_SCRIPT, 1, key, limit)
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, skipping rate limit for team %s", team_id)
        return True, 0
    return allowed == 1, math.ceil(float(retry_after))