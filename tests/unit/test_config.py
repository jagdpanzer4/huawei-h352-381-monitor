import pytest
from pydantic import ValidationError

from huawei_monitor.config import Settings


def valid_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "modem_url": "http://192.168.8.1",
        "modem_username": "admin",
        "modem_password": "local-password",
        "api_token": "a" * 32,
    }
    values.update(overrides)
    return Settings(**values)


def test_approved_timing_and_retention_defaults() -> None:
    settings = valid_settings()

    assert settings.sample_interval_seconds == 60
    assert settings.probe_interval_seconds == 15
    assert settings.retention_days == 90
    assert len(settings.probe_urls) == 2


def test_rejects_short_api_token() -> None:
    with pytest.raises(ValidationError):
        valid_settings(api_token="short")


def test_rejects_in_memory_database_path() -> None:
    with pytest.raises(ValidationError, match="persistent file path"):
        valid_settings(database_path=":memory:")


@pytest.mark.parametrize(
    "probe_urls",
    [
        ["https://one.example"],
        ["https://one.example", "https://two.example", "https://three.example"],
    ],
)
def test_rejects_probe_url_list_unless_exactly_two(probe_urls: list[str]) -> None:
    with pytest.raises(ValidationError):
        valid_settings(probe_urls=probe_urls)


@pytest.mark.parametrize(
    "probe_urls",
    [
        ("http://one.example", "https://two.example"),
        ("https://one.example", "http://two.example"),
        ("ftp://one.example", "https://two.example"),
    ],
)
def test_probe_urls_must_both_use_https(probe_urls: tuple[str, str]) -> None:
    with pytest.raises(ValidationError):
        valid_settings(probe_urls=probe_urls)
