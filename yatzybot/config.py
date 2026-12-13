from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_YATZY_URL_EN = "https://en.wikipedia.org/wiki/Yatzy"
DEFAULT_YATZY_URL_RU = "https://ru.wikipedia.org/wiki/Покер_на_костях"
DEFAULT_YAHTZEE_URL_EN = "https://en.wikipedia.org/wiki/Yahtzee"
DEFAULT_YAHTZEE_URL_RU = DEFAULT_YATZY_URL_RU


@dataclass(frozen=True, slots=True)
class Settings:
    token: str
    database_path: str = "yatzybot.db"
    inactivity_timeout: float = 1800
    max_bots: int = 5
    bot_action_delay: float = 5.0
    group_rate_limit: int = 20
    group_rate_window: float = 60.0
    group_rate_soft_fraction: float = 0.5
    rate_safety_margin: float = 0.05
    yatzy_url_en: str = DEFAULT_YATZY_URL_EN
    yatzy_url_ru: str = DEFAULT_YATZY_URL_RU
    yahtzee_url_en: str = DEFAULT_YAHTZEE_URL_EN
    yahtzee_url_ru: str = DEFAULT_YAHTZEE_URL_RU

    @classmethod
    def from_env(cls) -> Settings:
        token = os.environ.get("YATZYBOT_TOKEN")
        if not token:
            raise RuntimeError("YATZYBOT_TOKEN is required")
        settings = cls(
            token=token,
            database_path=os.environ.get("YATZYBOT_DB_PATH", "yatzybot.db"),
            inactivity_timeout=float(os.environ.get("YATZYBOT_TIMEOUT", "1800")),
            max_bots=int(os.environ.get("YATZYBOT_MAX_BOTS", "5")),
            bot_action_delay=float(os.environ.get("YATZYBOT_BOT_ACTION_DELAY", "5")),
            group_rate_limit=int(os.environ.get("YATZYBOT_GROUP_RATE_LIMIT", "20")),
            group_rate_window=float(os.environ.get("YATZYBOT_GROUP_RATE_WINDOW", "60")),
            group_rate_soft_fraction=float(
                os.environ.get("YATZYBOT_GROUP_RATE_SOFT_FRACTION", "0.5")
            ),
            rate_safety_margin=float(
                os.environ.get("YATZYBOT_RATE_SAFETY_MARGIN", "0.05")
            ),
            yatzy_url_en=os.environ.get("YATZYBOT_YATZY_URL_EN", DEFAULT_YATZY_URL_EN),
            yatzy_url_ru=os.environ.get("YATZYBOT_YATZY_URL_RU", DEFAULT_YATZY_URL_RU),
            yahtzee_url_en=os.environ.get(
                "YATZYBOT_YAHTZEE_URL_EN", DEFAULT_YAHTZEE_URL_EN
            ),
            yahtzee_url_ru=os.environ.get(
                "YATZYBOT_YAHTZEE_URL_RU", DEFAULT_YAHTZEE_URL_RU
            ),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.inactivity_timeout <= 0:
            raise ValueError("YATZYBOT_TIMEOUT must be positive")
        if self.max_bots not in range(1000):
            raise ValueError("YATZYBOT_MAX_BOTS must be between 0 and 999")
        if self.bot_action_delay < 0:
            raise ValueError("YATZYBOT_BOT_ACTION_DELAY must be non-negative")
        if self.group_rate_limit < 0 or self.group_rate_window <= 0:
            raise ValueError("Group rate limit and window are invalid")
        if not 0 < self.group_rate_soft_fraction < 1:
            raise ValueError("YATZYBOT_GROUP_RATE_SOFT_FRACTION must be between 0 and 1")
        if self.rate_safety_margin < 0:
            raise ValueError("YATZYBOT_RATE_SAFETY_MARGIN must be non-negative")
