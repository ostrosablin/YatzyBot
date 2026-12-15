from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Sequence, TypeVar

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from libyatzy import Category, Phase, PlayerKind, ScoreOption, Variant, YatzyGame
from libyatzy.rules import categories_for, max_category_score
from libyatzyai import PositionEvaluator

from .bot_players import ACTIVE_DIFFICULTIES, difficulty_label
from .catalog import (
    CATEGORY_ICONS,
    DICE_FACES,
    category_label,
    final_place_label,
    place_label,
    points_label,
    variant_label,
)
from .help import help_pages
from .i18n import Localizer, N_, Translator
from .keyboards import Action, callback_button
from .models import GameRecord, Lifecycle, Screen
from .scorecard_view import render_scorecard
from .service import Snapshot


Rows = list[list[InlineKeyboardButton]]
T = TypeVar("T")


@dataclass(slots=True)
class RenderedPanel:
    text: str
    reply_markup: InlineKeyboardMarkup


def _paginate(items: Sequence[T], page: int, size: int) -> tuple[list[T], int, int]:
    pages = max(1, (len(items) + size - 1) // size)
    page = min(max(0, page), pages - 1)
    return list(items[page * size : (page + 1) * size]), page, pages


def _score_ratio(option: ScoreOption, variant: Variant) -> float:
    return option.score / max_category_score(option.category, variant)


def _rank_score_options(
    options: Sequence[ScoreOption], game: YatzyGame
) -> list[ScoreOption]:
    order = {
        category: index
        for index, category in enumerate(categories_for(game.variant))
    }
    player = game.current_player
    evaluator = PositionEvaluator(game, player.player_id)
    base_rerolls = game.remaining_base_rerolls
    return sorted(
        options,
        key=lambda option: (
            -evaluator.score_equity(option, base_rerolls, player.saved_rerolls),
            -option.total,
            order[option.category],
        ),
    )


class PanelRenderer:
    def __init__(
        self,
        localizer: Localizer,
        rules_urls: dict[str, dict[str, str]],
        max_bots: int = 5,
    ) -> None:
        self.localizer = localizer
        self.rules_urls = rules_urls
        self.max_bots = max_bots

    def rules_url(self, locale: str, variant: Variant = Variant.YATZY) -> str:
        localized = self.rules_urls.get(locale, self.rules_urls["en"])
        family = "yahtzee" if variant.yahtzee else "yatzy"
        return localized[family]

    def main(self, locale: str, private: bool = False) -> RenderedPanel:
        tr = self.localizer.translator(locale)
        rows = [
            [
                callback_button(tr.gettext("🎲 Yatzy"), Action.CREATE, value=Variant.YATZY),
                callback_button(tr.gettext("💎 Yahtzee"), Action.CREATE, value=Variant.YAHTZEE),
            ],
            [
                callback_button(
                    tr.gettext("🔀 Forced Yatzy"),
                    Action.CREATE,
                    value=Variant.FORCED_YATZY,
                )
            ],
            [
                callback_button(
                    tr.gettext("🎲 Maxi Yatzy"),
                    Action.CREATE,
                    value=Variant.MAXI_YATZY,
                )
            ],
            [
                callback_button(
                    tr.gettext("🔀 Forced Maxi"),
                    Action.CREATE,
                    value=Variant.FORCED_MAXI_YATZY,
                )
            ],
            [
                callback_button(tr.gettext("🌍 Language"), Action.LANGUAGE),
                callback_button(tr.gettext("❓ Help"), Action.HELP),
            ],
        ]
        message = (
            N_(
                "<b>🎲 YatzyBot</b>\n"
                "Choose a game. Start it in the lobby, alone or with computer players."
            )
            if private
            else N_("<b>🎲 YatzyBot</b>\nChoose a variant to create a lobby. Players join with the panel buttons.")
        )
        return RenderedPanel(
            tr.gettext(message), InlineKeyboardMarkup(inline_keyboard=rows)
        )

    def language(
        self, locale: str, record: GameRecord | None = None
    ) -> RenderedPanel:
        tr = self.localizer.translator(locale)
        rows = [
            [
                callback_button("🇬🇧 English", Action.SET_LANGUAGE, record, "en"),
                callback_button("🇷🇺 Русский", Action.SET_LANGUAGE, record, "ru"),
            ],
            [
                callback_button(
                    tr.gettext("◀️ Back"),
                    Action.REFRESH if record is not None else Action.MAIN,
                    record,
                )
            ],
        ]
        return RenderedPanel(
            tr.gettext("🌍 <b>Choose language</b>"),
            InlineKeyboardMarkup(inline_keyboard=rows),
        )

    def help_direct(
        self,
        locale: str,
        variant: Variant = Variant.YATZY,
        page: int = 0,
    ) -> RenderedPanel:
        return self._help_panel(locale, variant, page)

    def render(self, snapshot: Snapshot) -> RenderedPanel:
        screen = snapshot.panel.view.screen
        if screen is Screen.CONFIRM:
            return self._confirm(snapshot)
        if screen is Screen.HELP:
            return self._help(snapshot)
        if screen is Screen.SCORES:
            return self._scores(snapshot)
        if screen is Screen.SCORECARD:
            return self._scorecard(snapshot)
        if screen is Screen.SCORING and snapshot.game.phase is Phase.AWAITING_ACTION:
            return self._scoring(snapshot)
        if snapshot.record.lifecycle is Lifecycle.LOBBY:
            return self._lobby(snapshot)
        if snapshot.game.phase.ended:
            return self._results(snapshot)
        return self._game(snapshot)

    @staticmethod
    def _raw_name(snapshot: Snapshot, user_id: int) -> str:
        return snapshot.names.get(user_id, f"#{user_id}")[:24]

    @staticmethod
    def _name(snapshot: Snapshot, user_id: int) -> str:
        return escape(PanelRenderer._raw_name(snapshot, user_id))

    @staticmethod
    def _mention(snapshot: Snapshot, user_id: int) -> str:
        player = snapshot.game.player_map.get(user_id)
        if player is not None and player.kind is PlayerKind.BOT:
            return f"<b>{PanelRenderer._name(snapshot, user_id)}</b>"
        return f'<a href="tg://user?id={user_id}">{PanelRenderer._name(snapshot, user_id)}</a>'

    def _tr(self, snapshot: Snapshot) -> Translator:
        return self.localizer.translator(snapshot.locale)

    def _variant_header(self, snapshot: Snapshot) -> str:
        return f"<b>🎲 {escape(variant_label(snapshot.game.variant, self._tr(snapshot)))}</b>"

    def _utility(self, snapshot: Snapshot, *, management: bool = True) -> Rows:
        record = snapshot.record
        tr = self._tr(snapshot)
        rows: Rows = [
            [
                callback_button(tr.gettext("🏆 Players & scores"), Action.SCORES, record),
                callback_button(tr.gettext("❓ Help"), Action.HELP, record),
            ]
        ]
        if management and snapshot.record.lifecycle in (Lifecycle.LOBBY, Lifecycle.ACTIVE):
            rows.append(
                [
                    callback_button(
                        tr.gettext("🚪 Leave"), Action.CONFIRM, record, "leave"
                    ),
                    callback_button(
                        tr.gettext("❌ End game"), Action.CONFIRM, record, "cancel"
                    ),
                ]
            )
        rows.append(
            [
                callback_button("🔄", Action.REFRESH, record),
                callback_button("🌍", Action.LANGUAGE, record),
            ]
        )
        return rows

    def _lobby(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        record = snapshot.record
        player_lines = []
        for player in game.players:
            if player.kind is PlayerKind.BOT:
                player_lines.append(self._name(snapshot, player.player_id))
                continue
            marker = "👮" if player.player_id == game.owner_id else "👤"
            player_lines.append(f"{marker} {self._name(snapshot, player.player_id)}")
        body = self._variant_header(snapshot) + "\n" + tr.gettext(
            "<b>Lobby · {count} players</b>\n{players}\n\n"
            "The administrator starts the game when everyone is ready. "
            "Turn order is decided by dice, with ties rolled again.",
            count=len(game.players),
            players="\n".join(player_lines),
        )
        rows: Rows = [
            [
                callback_button(tr.gettext("🎮 Join"), Action.JOIN, record),
                callback_button(tr.gettext("🚀 Start"), Action.START, record),
            ]
        ]
        bots = [player for player in game.players if player.kind is PlayerKind.BOT]
        if len(bots) < self.max_bots:
            rows.append(
                [
                    callback_button(
                        difficulty_label(difficulty, tr),
                        Action.ADD_BOT,
                        record,
                        str(int(difficulty)),
                    )
                    for difficulty in ACTIVE_DIFFICULTIES
                ]
            )
        if bots:
            rows.append(
                [callback_button("❌🤖", Action.REMOVE_BOT, record)]
            )
        rows += self._utility(snapshot)
        return RenderedPanel(body, InlineKeyboardMarkup(inline_keyboard=rows))

    def _game(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        record = snapshot.record
        current = game.current_player
        body = self._variant_header(snapshot) + "\n" + tr.gettext(
            "🔂 Round {round}/{rounds} · {player}'s turn",
            round=game.round,
            rounds=game.variant.round_count,
            player=self._mention(snapshot, current.player_id),
        )
        rows: Rows = []
        if game.phase is Phase.AWAITING_ROLL:
            body += "\n\n" + tr.gettext(
                "🎲 Ready to roll {count} dice.", count=game.variant.dice_count
            )
            rows.append(
                [callback_button(tr.gettext("🎲 Roll dice"), Action.ROLL, record)]
            )
        elif game.phase is Phase.AWAITING_ACTION and game.hand is not None:
            faces = " ".join(DICE_FACES[value] for value in game.hand)
            body += f"\n\n🎲 <b>{faces}</b>"
            body += "\n" + tr.gettext(
                "Rerolls used: {used}/2", used=game.rerolls_used
            )
            if game.variant.maxi:
                body += " · " + tr.ngettext(
                    "Saved reroll: {n}",
                    "Saved rerolls: {n}",
                    current.saved_rerolls,
                )
            if game.can_reroll():
                body += "\n" + tr.gettext(
                    "Tap a die to mark it for reroll. A ✓ marks the current selection."
                )
                rows.append(
                    [
                        callback_button(
                            DICE_FACES[value]
                            + ("✓" if index in game.reroll_selection else ""),
                            Action.DIE,
                            record,
                            str(index),
                        )
                        for index, value in enumerate(game.hand)
                    ]
                )
                controls = []
                if game.reroll_selection:
                    controls.append(
                        callback_button(
                            tr.gettext(
                                "🎲 Reroll ({count})", count=len(game.reroll_selection)
                            ),
                            Action.REROLL,
                            record,
                        )
                    )
                controls.extend(
                    [
                        callback_button(tr.gettext("*️⃣ All"), Action.ALL, record),
                        callback_button(tr.gettext("❌ Clear"), Action.CLEAR, record),
                    ]
                )
                rows.append(controls)
            else:
                body += "\n" + tr.gettext("No rerolls left — choose a scoring category.")
            options = _rank_score_options(
                current.scorecard.score_options(game.hand), game
            )
            if options:
                best = options[0]
                best_category = escape(category_label(best.category, tr, game.variant))
                best_points = points_label(best.total, tr)
                body += "\n" + tr.gettext(
                    "Best available: {category} · {points}",
                    category=best_category,
                    points=best_points,
                )
                rows.append(
                    [
                        callback_button(
                            tr.gettext("🎯 Choose scoring category"),
                            Action.SCORING,
                            record,
                        )
                    ]
                )
                if _score_ratio(best, game.variant) > 0.5:
                    rows.append(
                        [
                            callback_button(
                                tr.gettext(
                                    "⭐ Best move: {category} · {points}",
                                    category=best_category,
                                    points=best_points,
                                ),
                                Action.SCORE,
                                record,
                                best.category.value,
                            )
                        ]
                    )
        rows += self._utility(snapshot)
        return RenderedPanel(body, InlineKeyboardMarkup(inline_keyboard=rows))

    def _scores(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        record = snapshot.record
        lobby = game.phase is Phase.LOBBY
        if lobby:
            entries = [(0, player.player_id, 0, player) for player in game.players]
        else:
            players = game.player_map
            entries = [
                (standing.place, standing.player_id, standing.score, players[standing.player_id])
                for standing in game.standings
            ]
        page_entries, page, pages = _paginate(entries, snapshot.panel.view.page, 6)
        lines = [tr.gettext("<b>🏆 Players & scores</b>")]
        rows: Rows = []
        for place, player_id, score, player in page_entries:
            marker = "👮" if player_id == game.owner_id else "" if player.kind is PlayerKind.BOT else "👤"
            turn = "🔂 " if game.phase.active and game.current_player is player else ""
            inactive = "" if player.active else " · 🚪"
            score_text = "" if lobby else f" · {points_label(score, tr)}"
            saved_text = (
                f" · 🔁 {player.saved_rerolls}"
                if game.variant.maxi and not lobby
                else ""
            )
            prefix = f"{turn}{marker} " if marker else turn
            lines.append(
                f"{prefix}{self._name(snapshot, player_id)}"
                f"{score_text}{saved_text}{inactive}"
            )
            row = [
                callback_button(
                    f"📝 {self._raw_name(snapshot, player_id)}",
                    Action.SCORECARD,
                    record,
                    str(player_id),
                )
            ]
            if not game.phase.ended and len(game.players) > 1:
                row.append(
                    callback_button(
                        "🥾", Action.CONFIRM, record, f"kick.{player_id}"
                    )
                )
            rows.append(row)
            if not lobby and place:
                lines[-1] = f"{place_label(place)} " + lines[-1]
        if pages > 1:
            rows.append(self._page_buttons(record, page, pages))
        rows.append(
            [callback_button(tr.gettext("◀️ Back"), Action.GAME, record)]
        )
        rows += self._utility(snapshot, management=False)
        return RenderedPanel("\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows))

    @staticmethod
    def _page_buttons(record: GameRecord, page: int, pages: int) -> list[InlineKeyboardButton]:
        return [
            callback_button("◀️", Action.PAGE, record, str(max(0, page - 1))),
            callback_button(f"{page + 1}/{pages}", Action.REFRESH, record),
            callback_button("▶️", Action.PAGE, record, str(min(pages - 1, page + 1))),
        ]

    def _scorecard(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        player_id = snapshot.panel.view.player_id or game.current_player.player_id
        player = game.player_map.get(player_id, game.current_player)
        name = self._name(snapshot, player.player_id)
        lines = [
            f"<b>📝 {name}</b>",
            escape(variant_label(game.variant, tr)),
            render_scorecard(player.scorecard, game.variant, tr),
        ]
        rows = [
            [callback_button(tr.gettext("👥 All players"), Action.SCORES, snapshot.record)],
            [callback_button(tr.gettext("◀️ Back to game"), Action.GAME, snapshot.record)],
        ]
        return RenderedPanel("\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows))

    def _scoring(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        record = snapshot.record
        assert game.hand is not None
        options = _rank_score_options(
            game.current_player.scorecard.score_options(game.hand), game
        )
        page_options, page, pages = _paginate(options, snapshot.panel.view.page, 8)
        body = self._variant_header(snapshot) + "\n" + tr.gettext(
            "<b>🎯 Choose a scoring category</b>\n🎲 {dice}\n"
            "The shown score includes any bonuses. This ends your turn.",
            dice=" ".join(DICE_FACES[value] for value in game.hand),
        )
        rows: Rows = []
        for option in page_options:
            label = tr.gettext(
                "{icon} {category} · {points}",
                icon=CATEGORY_ICONS[option.category],
                category=category_label(option.category, tr, game.variant),
                points=points_label(option.total, tr),
            )
            if option.joker:
                label = "🃏 " + label
            action = Action.CONFIRM if option.score == 0 else Action.SCORE
            value = f"score.{option.category.value}" if option.score == 0 else option.category.value
            rows.append([callback_button(label, action, record, value)])
        if pages > 1:
            rows.append(self._page_buttons(record, page, pages))
        rows.append(
            [callback_button(tr.gettext("◀️ Back to dice"), Action.GAME, record)]
        )
        return RenderedPanel(body, InlineKeyboardMarkup(inline_keyboard=rows))

    def _help(self, snapshot: Snapshot) -> RenderedPanel:
        return self._help_panel(
            snapshot.locale,
            snapshot.game.variant,
            snapshot.panel.view.page,
            snapshot.record,
        )

    def _help_panel(
        self,
        locale: str,
        variant: Variant,
        page: int,
        record: GameRecord | None = None,
    ) -> RenderedPanel:
        tr = self.localizer.translator(locale)
        pages = help_pages(variant, tr)
        page = min(max(0, page), len(pages) - 1)
        rows: Rows = []
        if len(pages) > 1:
            rows.append(
                [
                    callback_button("◀️", Action.HELP_PAGE, record, str(max(0, page - 1))),
                    callback_button(f"{page + 1}/{len(pages)}", Action.HELP_PAGE, record, str(page)),
                    callback_button(
                        "▶️", Action.HELP_PAGE, record, str(min(len(pages) - 1, page + 1))
                    ),
                ]
            )
        rows.append(
            [
                InlineKeyboardButton(
                    text=tr.gettext("📖 Full rules"),
                    url=self.rules_url(locale, variant),
                )
            ]
        )
        rows.append(
            [
                callback_button(
                    tr.gettext("◀️ Back"),
                    Action.BACK if record is not None else Action.MAIN,
                    record,
                )
            ]
        )
        return RenderedPanel(pages[page], InlineKeyboardMarkup(inline_keyboard=rows))

    def _confirm(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        view = snapshot.panel.view
        action = view.confirm_action
        if action == "leave":
            message = (
                N_("Leave this game? Your remaining categories will be scored as zero.")
                if snapshot.game.phase.active
                else N_("Leave this lobby?")
            )
        elif action == "cancel":
            human_count = sum(
                player.kind is PlayerKind.HUMAN and player.active
                for player in snapshot.game.players
            )
            message = (
                N_("End this game for everyone? This cannot be undone.")
                if human_count > 1
                else N_("End this game? This cannot be undone.")
            )
        elif action == "kick":
            message = N_("Remove {player} from the game?")
        elif action == "score":
            message = N_("Score {category} for zero points? This ends your turn.")
        else:
            message = N_("Confirm action")
        values = {}
        if action == "kick" and view.confirm_target:
            values["player"] = self._name(snapshot, int(view.confirm_target))
        if action == "score" and view.confirm_target:
            values["category"] = escape(
                category_label(
                    Category(view.confirm_target), tr, snapshot.game.variant
                )
            )
        rows = [
            [
                callback_button(tr.gettext("✅ Yes"), Action.CONFIRM_YES, snapshot.record),
                callback_button(tr.gettext("❌ No"), Action.CONFIRM_NO, snapshot.record),
            ]
        ]
        return RenderedPanel(
            tr.gettext(message, **values), InlineKeyboardMarkup(inline_keyboard=rows)
        )

    def _results(self, snapshot: Snapshot) -> RenderedPanel:
        tr = self._tr(snapshot)
        game = snapshot.game
        cancelled = game.phase is Phase.CANCELLED
        lines = [
            tr.gettext("❌ <b>Game cancelled</b>")
            if cancelled
            else tr.gettext("🏁 <b>Final scores</b>")
        ]
        standings = game.standings
        scores = [standing.score for standing in standings]
        for standing in standings:
            marker = final_place_label(
                standing.place,
                len(standings),
                lowest=standing.score == min(scores, default=0),
                all_tied=len(set(scores)) <= 1,
            )
            lines.append(
                f"{marker} {self._name(snapshot, standing.player_id)}"
                f" · {points_label(standing.score, tr)}"
            )
        rows = [
            [callback_button(tr.gettext("🎲 New game"), Action.NEW_MENU)],
            [
                callback_button(
                    tr.gettext("🏆 Players & scores"), Action.SCORES, snapshot.record
                ),
                callback_button(tr.gettext("❓ Help"), Action.HELP, snapshot.record),
            ],
            [callback_button("🌍", Action.LANGUAGE, snapshot.record)],
        ]
        return RenderedPanel("\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows))
