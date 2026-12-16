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


# cost = 0 only checks the bucket. cost > 0 takes tokens out, even below zero.
TOKEN_LIMIT_SCRIPT = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local cost = tonumber(ARGV[2])
local refill_per_second = limit / 60

local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000

local saved = redis.call('HMGET', key, 'tokens_left', 'last_time')
local tokens_left = tonumber(saved[1]) or limit
local last_time = tonumber(saved[2]) or now

-- add back tokens for the time that passed
local seconds_passed = math.max(0, now - last_time)
tokens_left = math.min(limit, tokens_left + seconds_passed * refill_per_second)

-- is at least 1 token left?
local allowed = 0
local retry_after = 0
if tokens_left >= 1 then
    allowed = 1
else
    retry_after = (1 - tokens_left) / refill_per_second
end

-- take out what was used (this can go below zero)
tokens_left = tokens_left - cost

-- keep the data until the bucket is full again, plus 1 minute
local seconds_to_full = (limit - tokens_left) / refill_per_second
redis.call('HSET', key, 'tokens_left', tostring(tokens_left), 'last_time', string.format('%.6f', now))
redis.call('EXPIRE', key, math.ceil(seconds_to_full) + 60)

return {allowed, tostring(retry_after)}
"""


async def check_token_limit(redis: Redis, team_id: str, limit: int) -> tuple[bool, int]:
    """Before OpenAI: are any tokens left? Returns (allowed, seconds to wait)."""
    key = f"ratelimit:{team_id}:tpm"
    try:
        allowed, retry_after = await redis.eval(TOKEN_LIMIT_SCRIPT, 1, key, limit, 0)
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, skipping token limit for team %s", team_id)
        return True, 0
    return allowed == 1, math.ceil(float(retry_after))


async def use_tokens(redis: Redis, team_id: str, limit: int, tokens: int) -> None:
    """After OpenAI: take out the tokens that were really used."""
    key = f"ratelimit:{team_id}:tpm"
    try:
        await redis.eval(TOKEN_LIMIT_SCRIPT, 1, key, limit, tokens)
    except (ConnectionError, TimeoutError):
        logger.warning("Redis is down, could not count %s tokens for team %s", tokens, team_id)