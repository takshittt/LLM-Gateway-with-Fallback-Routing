import json

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from redis.asyncio import Redis

from app.budget import add_spend, get_spend
from app.config import Settings, get_settings
from app.deps import get_current_team, get_http_client, get_redis
from app.pricing import cost_in_micro_dollars, get_price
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

    # 4. Any money left this month?
    spent = await get_spend(redis, team.id)
    if spent >= team.monthly_budget_usd * 1_000_000:
        return error(402, "Monthly budget used up.", "budget_exceeded")

    # 5. Any tokens left? (this only looks, it takes nothing)
    allowed, retry_after = await check_token_limit(redis, team.id, team.tokens_per_minute)
    if not allowed:
        return rate_limited("Token limit reached. Try again later.", retry_after)

    # 6. Any requests left? (this takes 1 request)
    allowed, retry_after = await check_request_limit(redis, team.id, team.requests_per_minute)
    if not allowed:
        return rate_limited("Rate limit reached. Try again later.", retry_after)

    # 7. Forward to OpenAI with the GATEWAY's key (user's headers are never read)
    try:
        upstream = await client.post(
            f"{settings.openai_base_url}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
        )
    except httpx.TimeoutException:  # must come first: it's a kind of RequestError
        return error(504, "Upstream provider timed out.", "upstream_timeout")
    except httpx.RequestError:
        return error(502, "Could not reach upstream provider.", "upstream_unavailable")

    # 8. Take out the tokens and save the cost
    if upstream.status_code == 200:
        usage = upstream.json().get("usage") or {}
        await use_tokens(redis, team.id, team.tokens_per_minute, usage.get("total_tokens", 0))

        cost = cost_in_micro_dollars(
            price,
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
        )
        await add_spend(redis, team.id, cost)

    # 9. Pass OpenAI's answer back unchanged (same status, same bytes)
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )