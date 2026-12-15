from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.routes import chat
from app.teams import get_teams


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- startup: runs once when the server starts ---
    get_teams()  # a broken teams.yaml stops the server here
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=5.0),  # 5s to connect, 60s for everything else
    )
    yield  # the app runs and serves requests while we're "paused" here
    # --- shutdown: runs once when the server stops ---
    await app.state.http_client.aclose()


app = FastAPI(lifespan=lifespan)  # outside the function, not indented
app.include_router(chat.router)


@app.get("/health")
async def health():
    return {"status": "ok"}


