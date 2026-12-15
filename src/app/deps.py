import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis

from app.teams import Team, get_teams, hash_key

bearer = HTTPBearer(auto_error=False)


def get_http_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.http_client

def get_redis(request: Request) -> Redis:
    return request.app.state.redis

def get_current_team(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    teams: dict[str, Team] = Depends(get_teams),
) -> Team:
    if creds is None:
        raise HTTPException(status_code=401, detail="Invalid API key")

    key_hash = hash_key(creds.credentials)
    team = teams.get(key_hash)

    if team is None:
        raise HTTPException(status_code=401, detail="Invalid API key")

    return team