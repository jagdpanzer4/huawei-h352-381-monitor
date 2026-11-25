from pathlib import Path

from pydantic import AnyHttpUrl, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        validate_default=True,
        extra="ignore",
    )

    modem_url: AnyHttpUrl = "http://192.168.8.1"
    modem_username: str = ""
    modem_password: str = ""
    api_token: str = Field(min_length=32)
    database_path: Path = Path("data/monitor.db")
    sample_interval_seconds: int = Field(default=60, gt=0)
    probe_interval_seconds: int = Field(default=15, gt=0)
    retention_days: int = Field(default=90, gt=0)
    probe_urls: tuple[AnyHttpUrl, AnyHttpUrl] = (
        "https://www.google.com/generate_204",
        "https://www.cloudflare.com/",
    )

    @field_validator("database_path")
    @classmethod
    def require_persistent_database_path(cls, value: Path) -> Path:
        if str(value) == ":memory:":
            raise ValueError("database_path must be a persistent file path")
        return value

    @field_validator("probe_urls")
    @classmethod
    def require_https_probe_urls(
        cls, value: tuple[AnyHttpUrl, AnyHttpUrl]
    ) -> tuple[AnyHttpUrl, AnyHttpUrl]:
        if any(url.scheme != "https" for url in value):
            raise ValueError("both probe_urls must use HTTPS")
        return value
