from __future__ import annotations

import pytest
from yatzybot.config import Settings


ENVIRONMENT_KEYS = (
    "YATZYBOT_TOKEN",
    "YATZYBOT_DB_PATH",
    "YATZYBOT_TIMEOUT",
    "YATZYBOT_MAX_BOTS",
    "YATZYBOT_BOT_ACTION_DELAY",
    "YATZYBOT_GROUP_RATE_LIMIT",
    "YATZYBOT_GROUP_RATE_WINDOW",
    "YATZYBOT_GROUP_RATE_SOFT_FRACTION",
    "YATZYBOT_RATE_SAFETY_MARGIN",
    "YATZYBOT_YATZY_URL_EN",
    "YATZYBOT_YATZY_URL_RU",
    "YATZYBOT_YAHTZEE_URL_EN",
    "YATZYBOT_YAHTZEE_URL_RU",
)


def clear_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ENVIRONMENT_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_token_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_environment(monkeypatch)
    with pytest.raises(RuntimeError, match="YATZYBOT_TOKEN"):
        Settings.from_env()


def test_bot_action_delay_defaults_to_five_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_environment(monkeypatch)
    monkeypatch.setenv("YATZYBOT_TOKEN", "test-token")
    assert Settings.from_env().bot_action_delay == 5.0


def test_environment_configures_storage_timeout_rates_and_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_environment(monkeypatch)
    monkeypatch.setenv("YATZYBOT_TOKEN", "test-token")
    monkeypatch.setenv("YATZYBOT_DB_PATH", "/tmp/test-yatzy.db")
    monkeypatch.setenv("YATZYBOT_TIMEOUT", "12.5")
    monkeypatch.setenv("YATZYBOT_MAX_BOTS", "3")
    monkeypatch.setenv("YATZYBOT_BOT_ACTION_DELAY", "2.5")
    monkeypatch.setenv("YATZYBOT_GROUP_RATE_LIMIT", "10")
    monkeypatch.setenv("YATZYBOT_GROUP_RATE_WINDOW", "30")
    monkeypatch.setenv("YATZYBOT_GROUP_RATE_SOFT_FRACTION", "0.4")
    monkeypatch.setenv("YATZYBOT_RATE_SAFETY_MARGIN", "0.2")
    monkeypatch.setenv("YATZYBOT_YATZY_URL_EN", "https://example.com/custom")
    settings = Settings.from_env()
    assert settings.token == "test-token"
    assert settings.database_path == "/tmp/test-yatzy.db"
    assert settings.inactivity_timeout == 12.5
    assert settings.max_bots == 3
    assert settings.bot_action_delay == 2.5
    assert settings.group_rate_limit == 10
    assert settings.group_rate_window == 30
    assert settings.group_rate_soft_fraction == 0.4
    assert settings.rate_safety_margin == 0.2
    assert settings.yatzy_url_en == "https://example.com/custom"
    assert settings.yahtzee_url_en.endswith("/Yahtzee")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("YATZYBOT_TIMEOUT", "0"),
        ("YATZYBOT_MAX_BOTS", "-1"),
        ("YATZYBOT_MAX_BOTS", "1000"),
        ("YATZYBOT_BOT_ACTION_DELAY", "-0.1"),
        ("YATZYBOT_GROUP_RATE_LIMIT", "-1"),
        ("YATZYBOT_GROUP_RATE_WINDOW", "0"),
        ("YATZYBOT_GROUP_RATE_SOFT_FRACTION", "1"),
        ("YATZYBOT_RATE_SAFETY_MARGIN", "-0.1"),
    ],
)
def test_invalid_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, key: str, value: str
) -> None:
    clear_environment(monkeypatch)
    monkeypatch.setenv("YATZYBOT_TOKEN", "test-token")
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        Settings.from_env()
