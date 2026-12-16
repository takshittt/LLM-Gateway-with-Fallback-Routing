import hashlib
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

# teams.py -> app -> src -> project root
TEAMS_FILE = Path(__file__).resolve().parents[2] / "teams.yaml"


class Team(BaseModel):
    id: str
    name: str
    key_hashes: list[str]
    requests_per_minute: int = Field(default=3, gt=0)
    tokens_per_minute: int = Field(default=10_000, gt=0)
    monthly_budget_usd: float = Field(default=10, gt=0)


class TeamsConfig(BaseModel):
    teams: list[Team]


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def load_teams(path: Path) -> dict[str, Team]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    config = TeamsConfig.model_validate(data)

    teams_by_hash: dict[str, Team] = {}
    seen_ids: set[str] = set()

    for team in config.teams:
        if team.id in seen_ids:
            raise ValueError(f"Duplicate team id '{team.id}'")
        seen_ids.add(team.id)

        for key_hash in team.key_hashes:
            if key_hash in teams_by_hash:
                raise ValueError(f"Duplicate key hash in team '{team.id}'")
            teams_by_hash[key_hash] = team
    return teams_by_hash


@lru_cache
def get_teams() -> dict[str, Team]:
    return load_teams(TEAMS_FILE)