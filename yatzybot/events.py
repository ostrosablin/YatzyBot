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


def _turn_order_details(
    turn_order: list[int],
    order_rolls: list[dict[str, int]],
    translator: Translator,
    names: dict[int, str],
) -> str:
    lines = [translator.gettext("🎲 Turn-order rolls:")]
    remaining = turn_order.copy()
    rolls = iter(order_rolls)
    position = 1
    while len(remaining) > 1:
        contenders = remaining.copy()
        lines.append(translator.gettext("Position {position}:", position=position))
        while len(contenders) > 1:
            attempt = [next(rolls) for _ in contenders]
            lines.append(
                " · ".join(
                    f"{_name(item['player_id'], names)}: {DICE_FACES[item['value']]}"
                    for item in attempt
                )
            )
            highest = max(item["value"] for item in attempt)
            contenders = [item["player_id"] for item in attempt if item["value"] == highest]
            if len(contenders) > 1:
                players = ", ".join(_name(player_id, names) for player_id in contenders)
                lines.append(
                    translator.gettext(
                        "🤝 Tie: {players}. They roll again.", players=players
                    )
                )
        winner = contenders[0]
        lines.append(
            translator.gettext(
                "✅ {player} takes position {position}.",
                player=_name(winner, names),
                position=position,
            )
        )
        remaining.remove(winner)
        position += 1
        lines.append("")
    if remaining:
        lines.append(
            translator.gettext(
                "🔚 {player} takes the last position.",
                player=_name(remaining[0], names),
            )
        )
    return "\n".join(lines)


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
        turn_order = args["turn_order"]
        order = " → ".join(_name(user_id, names) for user_id in turn_order)
        message = translator.gettext(
            "🚀 <b>Game started!</b>\nTurn order: {order}", order=order
        )
        order_rolls = args.get("order_rolls", [])
        if order_rolls:
            message += "\n\n" + _turn_order_details(
                turn_order, order_rolls, translator, names
            )
        return message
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
        if variant.maxi and "saved_rerolls" in args:
            saved = args["saved_rerolls"]
            saved_text = translator.ngettext(
                "Saved reroll: {n}", "Saved rerolls: {n}", saved
            )
            if "saved_reroll_delta" in args:
                saved_text += f" ({args['saved_reroll_delta']:+})"
            message += f"\n\n🔁 {saved_text}"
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
        seconds = args.get("seconds", 0)
        if seconds >= 3600:
            hours = max(1, (seconds + 3599) // 3600)
            return translator.ngettext(
                "Only the administrator can do this. Retry in {n} hour.",
                "Only the administrator can do this. Retry in {n} hours.",
                hours,
            )
        minutes = max(1, (seconds + 59) // 60)
        return translator.ngettext(
            "Only the administrator can do this. Retry in {n} minute.",
            "Only the administrator can do this. Retry in {n} minutes.",
            minutes,
        )
    message = messages.get(notice.kind)
    if message is None:
        raise ValueError(f"Unsupported error: {notice!r}")
    return translator.gettext(message, **args)
