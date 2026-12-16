import json

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from redis.asyncio import Redis

from app.budget import budget_key, reserve, settle
from app.config import Settings, get_settings
from app.deps import get_current_team, get_http_client, get_redis
from app.pricing import cost_in_micro_dollars, estimate_cost, get_price
from app.rate_limit import check_request_limit, check_token_limit, use_tokens
from app.teams import Team

router = APIRouter()


def error(status: int, message: str, type_: str) -> JSONResponse:
    # OpenAI-style error body, so client SDKs can read it
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "type": type_}},
    )


def rate_limited(message: str, retry_after: int) -> JSONResponse:
    response = error(429, message, "rate_limit_error")
    response.headers["Retry-After"] = str(retry_after)
    return response


@router.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    client: httpx.AsyncClient = Depends(get_http_client),
    settings: Settings = Depends(get_settings),
    team: Team = Depends(get_current_team),
    redis: Redis = Depends(get_redis),
):
    # 1. Read the body as a plain dict (no strict schema: just forward it)
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return error(400, "Request body must be valid JSON.", "invalid_request_error")

    if not isinstance(body, dict):
        return error(400, "Request body must be a JSON object.", "invalid_request_error")

    # 2. Refuse streaming for now (milestone 6)
    if body.get("stream"):
        return error(400, "Streaming is not supported yet.", "invalid_request_error")

    # 3. Do we know this model's price? If not, we can't count its cost
    model = body.get("model")
    price = get_price(model) if isinstance(model, str) else None
    if price is None:
        return error(400, f"Model '{model}' is not supported.", "invalid_request_error")

    # 4. Any tokens left? (this only looks, it takes nothing)
    allowed, retry_after = await check_token_limit(redis, team.id, team.tokens_per_minute)
    if not allowed:
        return rate_limited("Token limit reached. Try again later.", retry_after)

    # 5. Any requests left? (this takes 1 request)
    allowed, retry_after = await check_request_limit(redis, team.id, team.requests_per_minute)
    if not allowed:
        return rate_limited("Rate limit reached. Try again later.", retry_after)

    # 6. Hold money for this request (a guess, corrected in step 8)
    key = budget_key(team.id)
    budget = int(team.monthly_budget_usd * 1_000_000)
    held = await reserve(redis, key, estimate_cost(price, body), budget)
    if held is None:
        return error(402, "Not enough budget left this month.", "budget_exceeded")

    real_cost = 0  # stays 0 if the call fails, so all the held money goes back
    try:
        # 7. Forward to OpenAI with the GATEWAY's key (user's headers are never read)
        upstream = await client.post(
            f"{settings.openai_base_url}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
        )
        if upstream.status_code == 200:
            usage = upstream.json().get("usage") or {}
            real_cost = cost_in_micro_dollars(
                price,
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
            )
            await use_tokens(redis, team.id, team.tokens_per_minute, usage.get("total_tokens", 0))
    except httpx.TimeoutException:  # must come first: it's a kind of RequestError
        return error(504, "Upstream provider timed out.", "upstream_timeout")
    except httpx.RequestError:
        return error(502, "Could not reach upstream provider.", "upstream_unavailable")
    finally:
        # 8. Always runs: swap the held money for the real cost
        await settle(redis, key, held, real_cost)

    # 9. Pass OpenAI's answer back unchanged (same status, same bytes)
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )