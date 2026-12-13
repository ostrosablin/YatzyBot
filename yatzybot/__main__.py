from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher

from .bot_runner import BotRunner
from .config import Settings
from .db import Database
from .handlers import create_router
from .i18n import Localizer
from .panels import PanelManager
from .screens import PanelRenderer
from .service import GameService
from .telegram_limits import TelegramRateLimiter


async def run() -> None:
    settings = Settings.from_env()
    database = Database(settings.database_path)
    await database.connect()
    bot = Bot(settings.token)
    localizer = Localizer()
    service = GameService(
        database,
        inactivity_timeout=settings.inactivity_timeout,
        localizer=localizer,
        max_bots=settings.max_bots,
    )
    renderer = PanelRenderer(
        localizer,
        {
            "en": {
                "yatzy": settings.yatzy_url_en,
                "yahtzee": settings.yahtzee_url_en,
            },
            "ru": {
                "yatzy": settings.yatzy_url_ru,
                "yahtzee": settings.yahtzee_url_ru,
            },
        },
        max_bots=settings.max_bots,
    )
    panels = PanelManager(
        bot,
        service,
        renderer,
        localizer,
        TelegramRateLimiter(
            group_limit=settings.group_rate_limit,
            group_window=settings.group_rate_window,
            soft_fraction=settings.group_rate_soft_fraction,
            safety_margin=settings.rate_safety_margin,
        ),
    )
    dispatcher = Dispatcher()
    bot_runner = BotRunner(
        service, panels, action_delay=settings.bot_action_delay
    )
    dispatcher.include_router(
        create_router(service, panels, localizer, bot_runner=bot_runner)
    )
    recovery_task = asyncio.create_task(panels.recovery_loop())
    bot_recovery_task = asyncio.create_task(bot_runner.recovery_loop())
    try:
        await dispatcher.start_polling(bot)
    finally:
        recovery_task.cancel()
        bot_recovery_task.cancel()
        await asyncio.gather(
            recovery_task, bot_recovery_task, return_exceptions=True
        )
        await database.close()
        await bot.session.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run())


if __name__ == "__main__":
    main()
