from __future__ import annotations

from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton

from .models import GameRecord


class Action(StrEnum):
    CREATE = "cr"
    NEW_MENU = "nm"
    MAIN = "mn"
    LANGUAGE = "ln"
    SET_LANGUAGE = "sl"
    JOIN = "jo"
    ADD_BOT = "ab"
    REMOVE_BOT = "rb"
    START = "st"
    ROLL = "ro"
    DIE = "di"
    ALL = "al"
    CLEAR = "cl"
    REROLL = "rr"
    SCORING = "sc"
    SCORE = "so"
    SCORES = "ss"
    SCORECARD = "sb"
    GAME = "gm"
    HELP = "he"
    HELP_PAGE = "hp"
    PAGE = "pa"
    BACK = "ba"
    CONFIRM = "cf"
    CONFIRM_YES = "cy"
    CONFIRM_NO = "cn"
    REFRESH = "re"


class GameCallback(CallbackData, prefix="y"):
    action: str
    game_id: int = 0
    revision: int = 0
    value: str = ""


def callback_button(
    text: str,
    action: Action,
    record: GameRecord | None = None,
    value: str = "",
) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text,
        callback_data=GameCallback(
            action=action.value,
            game_id=0 if record is None else record.game_id,
            revision=0 if record is None else record.revision,
            value=value,
        ).pack(),
    )
