import json

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from redis.asyncio import Redis

from app.config import Settings, get_settings
from app.deps import get_current_team, get_http_client, get_redis
from app.rate_limit import check_request_limit
from app.teams import Team

router = APIRouter()


def error(status: int, message: str, type_: str) -> JSONResponse:
    # OpenAI-style error body, so client SDKs can read it
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "type": type_}},
    )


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

    # 3. Check the team's rate limit
    allowed, retry_after = await check_request_limit(redis, team.id, team.requests_per_minute)
    if not allowed:
        response = error(429, "Rate limit reached. Try again later.", "rate_limit_error")
        response.headers["Retry-After"] = str(retry_after)
        return response

    # 4. Forward to OpenAI with the GATEWAY's key (user's headers are never read)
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

    # 5. Pass OpenAI's answer back unchanged (same status, same bytes)
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )