from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping

from libyatzyai import Controller, Difficulty, HeuristicController

from .bot_players import ACTIVE_DIFFICULTIES, bot_difficulty
from .panels import PanelManager
from .service import GameService


logger = logging.getLogger(__name__)


class BotRunner:
    def __init__(
        self,
        service: GameService,
        panels: PanelManager,
        *,
        controllers: Mapping[Difficulty, Controller] | None = None,
        recovery_interval: float = 5.0,
        action_delay: float = 5.0,
    ) -> None:
        self.service = service
        self.panels = panels
        self.controllers = dict(
            controllers
            or {
                difficulty: HeuristicController(difficulty)
                for difficulty in ACTIVE_DIFFICULTIES
            }
        )
        if action_delay < 0:
            raise ValueError("Bot action delay must be non-negative")
        self.recovery_interval = recovery_interval
        self.action_delay = action_delay
        self._locks: dict[int, asyncio.Lock] = {}

    def _lock(self, game_id: int) -> asyncio.Lock:
        return self._locks.setdefault(game_id, asyncio.Lock())

    async def run_game(self, game_id: int) -> None:
        async with self._lock(game_id):
            for _ in range(1024):
                snapshot = await self.service.snapshot(game_id)
                if snapshot is None or not snapshot.is_bot_turn:
                    return
                player_id = snapshot.game.current_player.player_id
                difficulty = bot_difficulty(player_id) or Difficulty.HARD
                controller = self.controllers.get(difficulty)
                if controller is None:
                    controller = HeuristicController(difficulty)
                try:
                    action = await asyncio.to_thread(
                        controller.choose_action, snapshot.game, player_id
                    )
                    outcome = await self.service.apply_bot_action(
                        game_id, snapshot.record.revision, action
                    )
                    if not outcome.ok:
                        logger.warning("Bot action was rejected in game %s: %s", game_id, outcome.errors)
                        return
                    await self.panels.publish_and_deliver(outcome)
                    await asyncio.sleep(self.action_delay)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Bot turn failed in game %s", game_id)
                    return
            logger.error("Bot action limit reached in game %s", game_id)

    async def recover(self) -> None:
        game_ids = await self.service.active_bot_game_ids()
        await asyncio.gather(*(self.run_game(game_id) for game_id in game_ids))

    async def recovery_loop(self) -> None:
        while True:
            await self.recover()
            await asyncio.sleep(self.recovery_interval)
