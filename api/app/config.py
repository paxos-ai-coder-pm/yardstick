from pathlib import Path

# AI-projects/ when running from the repository (api/app/config.py). In Docker the app sits at
# /app/app, which has no such parent; LOLO_PATH and NINETOFIVE_PATH point at the mounts there.
_parents = Path(__file__).resolve().parents
_PROJECTS = _parents[3] if len(_parents) > 3 else Path("/imports")
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://yardstick:yardstick@localhost:5432/yardstick"

    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    gemini_api_key: str | None = None
    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    # DeepSeek defaults: a cheap model under test, and a different, stronger model as judge.
    default_deepseek_model: str = "deepseek-flash"
    default_deepseek_judge: str = "deepseek-v4-pro"
    lmstudio_base_url: str = "http://localhost:1234/v1"

    # Default live models. LM Studio is used when no Anthropic key is set.
    default_local_model: str = "google/gemma-3-4b"
    default_local_judge: str = "openai/gpt-oss-20b"
    default_embedding_model: str = "text-embedding-nomic-embed-text-v1.5"

    # Budget defaults. Users can change them in Settings; stored values win.
    experiment_cap_usd: float = 2.0
    monthly_cap_usd: float = 20.0
    confirm_threshold_usd: float = 0.50

    sandbox_image: str = "python:3.12-slim"
    worker_enabled: bool = True
    seed_demo_data: bool = True
    # Read-only sources for the importers. Defaults assume the sibling folders in AI-projects.
    lolo_path: str = str(_PROJECTS / "loop_agent")
    ninetofive_path: str = str(_PROJECTS / "vikrants-dev-studio")
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
