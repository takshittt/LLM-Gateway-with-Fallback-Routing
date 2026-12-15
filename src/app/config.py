from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: str                                  # no default = required
    openai_base_url: str = "https://api.openai.com/v1"   # default, can be overridden
    redis_url: str = "redis://localhost:6379/0"
    

@lru_cache
def get_settings() -> Settings:
    return Settings()