from __future__ import annotations

import random
from typing import Protocol

from libyatzy import YatzyGame

from .actions import Action, legal_actions


class Controller(Protocol):
    def choose_action(self, game: YatzyGame, player_id: int) -> Action: ...


class RandomController:
    def __init__(self, *, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()

    def choose_action(self, game: YatzyGame, player_id: int) -> Action:
        if game.current_player.player_id != player_id:
            raise ValueError("A controller can only choose for the current player")
        actions = legal_actions(game)
        if not actions:
            raise ValueError("No legal actions are available")
        return self._rng.choice(actions)
