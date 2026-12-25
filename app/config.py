from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LINKGUARD_", env_file=".env", protected_namespaces=())

    # not in the project folder: OneDrive locks live SQLite files
    database_path: Path = Path.home() / ".linkguard" / "linkguard.db"
    base_url: str = "http://127.0.0.1:8000"
    model_dir: Path = PROJECT_ROOT / "models"

    cache_size: int = 10_000  # 0 disables the cache
    click_buffering: bool = True
    click_queue_size: int = 50_000
    click_batch_size: int = 500
    click_flush_seconds: float = 0.5

    rate_limit_per_minute: int = 20
    inspect_per_minute: int = 60
    password_attempts_per_minute: int = 10
    trusted_proxies: int = 0
    metrics_token: str | None = None  # unset: loopback only
