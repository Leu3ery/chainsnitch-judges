"""Application settings loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    xai_api_key: str = ""
    grok_model: str = "x-ai/grok-4.7"
    xai_base_url: str = "https://api.x.ai/v1"
    grok_use_native_tools: bool = True
    openrouter_web_search: bool = True
    olostep_api_key: str = ""

    max_steps: int = 30
    case_timeout_seconds: float = 120.0
    max_tokens: int = 120_000
    data_dir: Path = ROOT_DIR / "data"
    recordings_dir: Path = ROOT_DIR / "recordings"
    labels_path: Path = Path(__file__).resolve().parent / "data" / "labels.json"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    routescan_base_url: str = "https://api.routescan.io/v2/network/mainnet/evm"
    midgard_base_url: str = "https://gateway.liquify.com/chain/thorchain_midgard/v2"
    mempool_base_url: str = "https://mempool.space/api"
    http_timeout_seconds: float = 15.0
    http_max_concurrency: int = 4

    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def cases_dir(self) -> Path:
        return self.data_dir / "cases"

    @property
    def grok_configured(self) -> bool:
        return bool(self.xai_api_key.strip())

    @property
    def native_tools(self) -> list[str]:
        if self.grok_use_native_tools:
            return ["web_search", "x_search", "code_execution"]
        if self.olostep_api_key.strip() or (
            self.openrouter_web_search and "openrouter.ai" in self.xai_base_url.lower()
        ):
            return ["web_search"]
        return []


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
