from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    NOT_IN_GAME = "not_in_game"
    ALREADY_IN_GAME = "already_in_game"
    GAME_IN_PROGRESS = "game_in_progress"
    WRONG_STATE = "wrong_state"
    NOT_YOUR_TURN = "not_your_turn"
    OWNER_ONLY = "owner_only"
    INVALID_DICE = "invalid_dice"
    NO_SELECTION = "no_selection"
    NO_REROLLS = "no_rerolls"
    CATEGORY_UNAVAILABLE = "category_unavailable"
    PLAYER_NOT_ACTIVE = "player_not_active"
    UNKNOWN_ACTION = "unknown_action"


class GameError(Exception):
    def __init__(self, code: ErrorCode, **parameters: Any) -> None:
        super().__init__(code.value)
        self.code = code
        self.parameters = parameters
