from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from redis.asyncio import Redis

from app.config import get_settings
from app.routes import chat
from app.teams import get_teams


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup: runs once when the server starts ---
    get_teams()  # a broken teams.yaml stops the server here
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=5.0),  # 5s to connect, 60s for everything else
    )
    app.state.redis = Redis.from_url(
        get_settings().redis_url,
        decode_responses=True,
        socket_connect_timeout=1,  # wait at most 1s to connect
        socket_timeout=1,          # wait at most 1s for an answer
    )

    yield  # the app runs and serves requests while we're "paused" here

    # --- shutdown: runs once when the server stops ---
    await app.state.http_client.aclose()
    await app.state.redis.aclose()


app = FastAPI(lifespan=lifespan)
app.include_router(chat.router)


@app.get("/health")
async def health():
    return {"status": "ok"}