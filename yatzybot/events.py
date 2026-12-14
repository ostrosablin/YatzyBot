from __future__ import annotations

from html import escape
from typing import Iterable

from libyatzy import EventKind, GameEvent, Scorecard, Variant

from .catalog import (
    DICE_FACES,
    category_label,
    final_place_label,
    place_label,
    points_label,
)
from .i18n import N_, Translator
from .models import Notice
from .scorecard_view import render_scorecard


def project_events(events: Iterable[GameEvent]) -> list[Notice]:
    notices: list[Notice] = []
    for event in events:
        if event.kind in (
            EventKind.GAME_CREATED,
            EventKind.TURN_STARTED,
            EventKind.DICE_ROLLED,
        ):
            continue
        data = dict(event.data)
        if event.player_id is not None:
            data.setdefault("player_id", event.player_id)
        notices.append(Notice(event.kind.value, data))
    return notices


def _name(user_id: int, names: dict[int, str]) -> str:
    return escape(names.get(user_id, f"#{user_id}"))


def render_notice(
    notice: Notice,
    translator: Translator,
    names: dict[int, str],
    variant: Variant = Variant.YATZY,
) -> str:
    args = notice.args
    kind = notice.kind
    if kind == EventKind.PLAYER_JOINED.value:
        return translator.gettext(
            "🎮 {player} joined the game.", player=_name(args["player_id"], names)
        )
    if kind == EventKind.GAME_STARTED.value:
        order = " → ".join(_name(user_id, names) for user_id in args["turn_order"])
        return translator.gettext(
            "🚀 <b>Game started!</b>\nTurn order: {order}", order=order
        )
    if kind == "automatic_move":
        from libyatzy import Category

        category = category_label(Category(args["category"]), translator, variant)
        return translator.gettext(
            "ℹ️ No rerolls left and only one valid move. "
            "<b>{category}</b> was scored automatically.",
            category=escape(category),
        )
    if kind == EventKind.TURN_SCORED.value:
        from libyatzy import Category

        category = category_label(Category(args["category"]), translator, variant)
        bonuses = []
        if args.get("upper_bonus"):
            bonuses.append(
                translator.gettext(
                    "upper bonus +{amount}", amount=args["upper_bonus"]
                )
            )
        if args.get("yahtzee_bonus"):
            bonuses.append(
                translator.gettext(
                    "Yahtzee bonus +{amount}", amount=args["yahtzee_bonus"]
                )
            )
        suffix = f" · {', '.join(bonuses)}" if bonuses else ""
        message = translator.gettext(
            "💰 {player}: <b>{category}</b> · {points}{suffix}",
            player=_name(args["player_id"], names),
            category=escape(category),
            points=points_label(args["score"], translator),
            suffix=suffix,
        )
        history = args.get("dice_history", [])
        if history:
            rolls = "\n".join(
                f"{index}. "
                + " ".join(DICE_FACES[value] for value in dice)
                for index, dice in enumerate(history, start=1)
            )
            message += "\n\n" + translator.gettext(
                "🎲 Dice history:\n{history}", history=rolls
            )
        serialized_scorecard = args.get("scorecard")
        if serialized_scorecard is not None:
            scorecard = Scorecard.deserialize(variant, serialized_scorecard)
            message += "\n\n" + translator.gettext(
                "📝 Scorecard:\n{scorecard}",
                scorecard=render_scorecard(scorecard, variant, translator),
            )
        return message
    if kind == EventKind.PLAYER_LEFT.value:
        player = _name(args["player_id"], names)
        if args.get("initiator_id", args["player_id"]) != args["player_id"]:
            return translator.gettext("🥾 {player} was removed from the game.", player=player)
        return translator.gettext("🚪 {player} left the game.", player=player)
    if kind == EventKind.OWNER_CHANGED.value:
        return translator.gettext(
            "👮 {player} is the new game administrator.",
            player=_name(args["new_id"], names),
        )
    if kind == EventKind.GAME_FINISHED.value:
        if args.get("cancelled"):
            return translator.gettext("❌ Game cancelled.")
        lines = [translator.gettext("🏁 <b>Final scores</b>")]
        standings = args.get("standings", [])
        scores = [standing["score"] for standing in standings]
        for standing in standings:
            marker = final_place_label(
                standing["place"],
                len(standings),
                lowest=standing["score"] == min(scores, default=0),
                all_tied=len(set(scores)) <= 1,
            )
            lines.append(
                f"{marker} "
                f"{_name(standing['player_id'], names)} · "
                f"{points_label(standing['score'], translator)}"
            )
        return "\n".join(lines)
    raise ValueError(f"Unsupported notice: {notice!r}")


def render_error(
    notice: Notice, translator: Translator, names: dict[int, str] | None = None
) -> str:
    names = names or {}
    args = notice.args
    messages = {
        "wrong_state": N_("This action is not available in the current phase."),
        "not_in_game": N_("You are not in this game."),
        "player_not_active": N_("You have already left this game."),
        "game_in_progress": N_("There is already an active game in this chat."),
        "no_game": N_("There is no active game in this chat."),
        "already_in_game": N_("You have already joined this lobby."),
        "stale": N_("This panel is outdated. Use the latest one."),
        "unknown_action": N_("This action is no longer available."),
        "no_selection": N_("Select at least one die to reroll."),
        "no_rerolls": N_("No rerolls are available. Choose a scoring category."),
        "invalid_dice": N_("The selected dice are invalid. Refresh the panel."),
        "category_unavailable": N_("This scoring category is no longer available."),
        "bot_limit": N_("This lobby allows at most {limit} computer players."),
        "no_bots": N_("There are no computer players to remove."),
    }
    if notice.kind == "not_your_turn":
        return translator.gettext(
            "It is {player}'s turn now.",
            player=_name(args["expected_player"], names),
        )
    if notice.kind == "owner_only":
        minutes = max(1, (args.get("seconds", 0) + 59) // 60)
        return translator.ngettext(
            "Only the administrator can do this. Retry in {n} minute.",
            "Only the administrator can do this. Retry in {n} minutes.",
            minutes,
        )
    message = messages.get(notice.kind)
    if message is None:
        raise ValueError(f"Unsupported error: {notice!r}")
    return translator.gettext(message, **args)
