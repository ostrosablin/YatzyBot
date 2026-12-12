from __future__ import annotations

from libyatzyai import Difficulty

from .i18n import N_, Translator


ACTIVE_DIFFICULTIES = (Difficulty.HARD, Difficulty.MEDIUM, Difficulty.EASY)
DIFFICULTY_LABELS = {
    Difficulty.VERY_EASY: N_("🤖🥉 Very Easy"),
    Difficulty.EASY: N_("🤖🥉 Easy"),
    Difficulty.MEDIUM: N_("🤖🥈 Medium"),
    Difficulty.HARD: N_("🤖🥇 Hard"),
    Difficulty.VERY_HARD: N_("🤖🥇 Very Hard"),
}


def difficulty_label(difficulty: Difficulty, translator: Translator) -> str:
    return translator.gettext(DIFFICULTY_LABELS[difficulty])


def bot_player_id(difficulty: Difficulty, number: int) -> int:
    level = Difficulty(difficulty)
    if number not in range(1, 1000):
        raise ValueError("Bot number must be between 1 and 999")
    return -(int(level) * 1000 + number)


def bot_number(player_id: int) -> int | None:
    if player_id >= 0:
        return None
    number = -player_id % 1000
    try:
        Difficulty(-player_id // 1000)
    except ValueError:
        return None
    return number or None


def bot_difficulty(player_id: int) -> Difficulty | None:
    if bot_number(player_id) is None:
        return None
    return Difficulty(-player_id // 1000)


def bot_display_name(
    player_id: int,
    *,
    numbered: bool,
    fallback: str | None = None,
    translator: Translator | None = None,
) -> str:
    difficulty = bot_difficulty(player_id)
    number = bot_number(player_id)
    if difficulty is None or number is None:
        return fallback or f"🤖 #{player_id}"
    name = (
        difficulty_label(difficulty, translator)
        if translator is not None
        else DIFFICULTY_LABELS[difficulty]
    )
    return f"{name} #{number}" if numbered else name
