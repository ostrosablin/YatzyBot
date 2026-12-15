from __future__ import annotations

from html import unescape

import pytest
from aiogram.types import InlineKeyboardMarkup
from libyatzy import Category, Phase, Variant
from libyatzy.rules import categories_for
from libyatzyai import Difficulty
from yatzybot.catalog import CATEGORY_ICONS
from yatzybot.i18n import Localizer
from yatzybot.keyboards import Action, GameCallback
from yatzybot.models import Lifecycle, PlayerIdentity
from yatzybot.scorecard_view import display_width
from yatzybot.screens import PanelRenderer
from yatzybot.service import GameService


RULES = {
    "en": {"yatzy": "https://en.example/yatzy", "yahtzee": "https://en.example/yahtzee"},
    "ru": {"yatzy": "https://ru.example/yatzy", "yahtzee": "https://ru.example/yahtzee"},
}


def renderer() -> PanelRenderer:
    return PanelRenderer(Localizer(), RULES)


def callbacks(markup: InlineKeyboardMarkup) -> list[GameCallback]:
    return [
        GameCallback.unpack(button.callback_data)
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    ]


def test_main_menu_has_all_variants_and_compact_callbacks() -> None:
    rendered = renderer().main("en")
    data = callbacks(rendered.reply_markup)
    assert {item.value for item in data if item.action == "cr"} == {
        variant.value for variant in Variant
    }
    assert all(len(item.pack()) <= 64 for item in data)
    russian = renderer().main("ru")
    assert russian.text
    forced_maxi_row = next(
        row
        for row in russian.reply_markup.inline_keyboard
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).value
            == Variant.FORCED_MAXI_YATZY.value
            for button in row
        )
    )
    assert len(forced_maxi_row) == 1
    assert forced_maxi_row[0].text == "🔀 Последовательное Макси"


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("variant", list(Variant))
async def test_every_game_screen_fits_telegram(
    service: GameService, alice: PlayerIdentity, locale: str, variant: Variant
) -> None:
    created = await service.create_lobby(42, alice, variant)
    assert created.ok and created.game_id is not None
    await service.set_chat_language(42, locale, created.game_id)
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    rolled = await service.roll(42, alice, created.game_id, started.revision)
    assert rolled.ok
    panel_renderer = renderer()
    for action, value in (
        ("game", ""),
        ("scoring", ""),
        ("scores", ""),
        ("scorecard", "1"),
        ("help", ""),
        ("confirm", "cancel"),
    ):
        outcome = await service.navigate(42, alice, created.game_id, action, value)
        assert outcome.ok, outcome.errors
        snapshot = await service.snapshot(created.game_id)
        assert snapshot
        rendered = panel_renderer.render(snapshot)
        assert rendered.text and len(rendered.text) <= 4096
        assert all(
            len(button.callback_data.encode()) <= 64
            for row in rendered.reply_markup.inline_keyboard
            for button in row
            if button.callback_data
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("with_bot", [False, True])
async def test_cancel_confirmation_for_single_human(
    service: GameService,
    alice: PlayerIdentity,
    locale: str,
    with_bot: bool,
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    revision = created.revision
    if with_bot:
        added = await service.add_bot(
            42, alice, created.game_id, revision, Difficulty.HARD
        )
        assert added.ok
        revision = added.revision
    started = await service.start(42, alice, created.game_id, revision)
    assert started.ok
    await service.set_chat_language(42, locale, created.game_id)
    await service.navigate(42, alice, created.game_id, "confirm", "cancel")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    expected = {
        "en": "End this game? This cannot be undone.",
        "ru": "Завершить игру? Это действие нельзя отменить.",
    }
    assert rendered.text == expected[locale]


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "ru"])
async def test_cancel_confirmation_for_multiple_humans(
    service: GameService,
    alice: PlayerIdentity,
    bob: PlayerIdentity,
    locale: str,
) -> None:
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.game_id is not None
    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok
    started = await service.start(-100, alice, created.game_id, joined.revision)
    assert started.ok
    await service.set_chat_language(-100, locale, created.game_id)
    await service.navigate(-100, alice, created.game_id, "confirm", "cancel")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    expected = {
        "en": "End this game for everyone? This cannot be undone.",
        "ru": "Завершить игру для всех? Это действие нельзя отменить.",
    }
    assert rendered.text == expected[locale]


@pytest.mark.asyncio
async def test_dice_keyboard_is_sorted_emoji_only_and_marks_selection(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    rolled = await service.roll(
        42, alice, created.game_id, started.revision, [6, 1, 3, 2, 1]
    )
    await service.toggle_die(42, alice, created.game_id, rolled.revision, 0)
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    dice_row = next(
        row
        for row in rendered.reply_markup.inline_keyboard
        if len(row) == 5 and all(button.callback_data for button in row)
    )
    assert [button.text for button in dice_row] == ["1️⃣✓", "1️⃣", "2️⃣", "3️⃣", "6️⃣"]
    assert "1️⃣ 1️⃣ 2️⃣ 3️⃣ 6️⃣" in rendered.text
    assert [GameCallback.unpack(button.callback_data).value for button in dice_row] == [
        "0",
        "1",
        "2",
        "3",
        "4",
    ]


@pytest.mark.asyncio
async def test_best_move_values_upper_bonus_and_gets_a_direct_button(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    started = await service.start(42, alice, created.game_id, created.revision)
    rolled = await service.roll(
        42, alice, created.game_id, started.revision, [2, 6, 6, 6, 6]
    )
    assert rolled.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    assert "Best available: Sixes · 24 points" in rendered.text
    assert "Best available: Chance" not in rendered.text
    rows = rendered.reply_markup.inline_keyboard
    scoring_row = next(
        index
        for index, row in enumerate(rows)
        if any(
            button.callback_data
            and GameCallback.unpack(button.callback_data).action == Action.SCORING.value
            for button in row
        )
    )
    best_button = rows[scoring_row + 1][0]
    assert best_button.text == "⭐ Best move: Sixes · 24 points"
    assert best_button.callback_data is not None
    best_callback = GameCallback.unpack(best_button.callback_data)
    assert best_callback.action == Action.SCORE.value
    assert best_callback.value == Category.SIXES.value


@pytest.mark.asyncio
async def test_best_move_prefers_full_house_over_max_ratio_pair(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    started = await service.start(42, alice, created.game_id, created.revision)
    rolled = await service.roll(
        42, alice, created.game_id, started.revision, [4, 4, 6, 6, 6]
    )
    assert rolled.ok

    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)

    assert "Best available: Full house · 26 points" in rendered.text
    assert "Best available: One pair" not in rendered.text
    best = next(
        item
        for item in callbacks(rendered.reply_markup)
        if item.action == Action.SCORE.value
    )
    assert best.value == Category.FULL_HOUSE.value


@pytest.mark.asyncio
async def test_weak_move_has_no_button_and_does_not_default_to_chance(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    started = await service.start(42, alice, created.game_id, created.revision)
    await service.roll(
        42, alice, created.game_id, started.revision, [1, 1, 2, 2, 6]
    )
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    assert "Best available: Ones · 2 points" in rendered.text
    assert "Best available: Chance" not in rendered.text
    assert not any(
        item.action == Action.SCORE.value for item in callbacks(rendered.reply_markup)
    )


@pytest.mark.asyncio
async def test_maxi_has_six_dice_and_paginated_scoring(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.MAXI_YATZY)
    assert created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    rolled = await service.roll(42, alice, created.game_id, started.revision)
    await service.navigate(42, alice, created.game_id, "scoring")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    scoring = [
        item
        for item in callbacks(rendered.reply_markup)
        if item.action in (Action.SCORE.value, Action.CONFIRM.value)
    ]
    assert len(scoring) == 8
    paged = await service.navigate(42, alice, created.game_id, "page", "2")
    assert paged.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    scoring = [
        item
        for item in callbacks(rendered.reply_markup)
        if item.action in (Action.SCORE.value, Action.CONFIRM.value)
    ]
    assert len(scoring) == 4
    await service.navigate(42, alice, created.game_id, "game")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    assert any(len(row) == 6 for row in rendered.reply_markup.inline_keyboard)


@pytest.mark.asyncio
async def test_players_and_scores_show_saved_rerolls_for_maxi(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.MAXI_YATZY)
    assert created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    await service.navigate(42, alice, created.game_id, "scores")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    snapshot.game.current_player.saved_rerolls = 7

    rendered = renderer().render(snapshot)

    assert "Alice · 0 points · 🔁 7" in rendered.text


@pytest.mark.asyncio
async def test_scorecard_is_single_player_aligned_monospace_text(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.MAXI_YATZY)
    assert created.game_id is not None
    await service.navigate(42, alice, created.game_id, "scorecard", "1")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    snapshot.game.current_player.scorecard.scores[Category.ONES] = 3
    snapshot.game.current_player.scorecard.scores[Category.SIXES] = 30
    snapshot.game.current_player.scorecard.scores[Category.CHANCE] = 17
    rendered = renderer().render(snapshot)
    assert "Alice" in rendered.text
    assert "<pre>" in rendered.text and "<code>" not in rendered.text
    assert "Three pairs" in rendered.text
    assert "Total" in rendered.text
    assert "Bob" not in rendered.text

    table = unescape(rendered.text.split("<pre>", 1)[1].split("</pre>", 1)[0])
    assert all(
        CATEGORY_ICONS[category] in table
        for category in categories_for(Variant.MAXI_YATZY)
    )
    assert "🔼 Upper section" in table
    lines = table.splitlines()
    upper = next(line for line in lines if "Upper section" in line)
    assert upper.endswith("33/84 (+5)")
    assert lines[-1].startswith("🔽 Lower section")
    assert lines[-1].endswith("17")
    ones = next(line for line in lines if "Ones" in line)
    twos = next(line for line in lines if "Twos" in line)
    sixes = next(line for line in lines if "Sixes" in line)
    assert ones.endswith("3") and twos.endswith("—") and sixes.endswith("30")
    assert display_width(ones) == display_width(twos) == display_width(sixes)
    assert ones.rindex("3") == sixes.rindex("30") + 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("player_count", "markers"),
    [
        (1, ["🥇"]),
        (2, ["🥇", "🍭"]),
        (3, ["🥇", "🥈", "🍭"]),
        (4, ["🥇", "🥈", "🥉", "🍭"]),
        (5, ["🥇", "🥈", "🥉", "🍭", "🍭"]),
    ],
)
async def test_final_score_markers_for_every_player_count(
    service: GameService,
    alice: PlayerIdentity,
    player_count: int,
    markers: list[str],
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    revision = created.revision
    for user_id in range(2, player_count + 1):
        joined = await service.join(
            42,
            PlayerIdentity(user_id, f"Player {user_id}"),
            created.game_id,
            revision,
        )
        assert joined.ok
        revision = joined.revision
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    snapshot.game.phase = Phase.FINISHED
    snapshot.record.lifecycle = Lifecycle.FINISHED
    for index, player in enumerate(snapshot.game.players):
        player.scorecard.scores[Category.CHANCE] = 50 - index * 10
    rendered = renderer().render(snapshot)
    result_lines = rendered.text.splitlines()[1:]
    assert [line.split(" ", 1)[0] for line in result_lines] == markers


@pytest.mark.asyncio
async def test_help_links_and_zero_score_confirmation(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YAHTZEE)
    assert created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    rolled = await service.roll(42, alice, created.game_id, started.revision, [6] * 5)
    await service.navigate(42, alice, created.game_id, "scoring")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = renderer().render(snapshot)
    zero = next(
        item
        for item in callbacks(rendered.reply_markup)
        if item.value == "score.on"
    )
    assert zero.action == Action.CONFIRM.value
    await service.navigate(42, alice, created.game_id, "help")
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    helped = renderer().render(snapshot)
    assert any(
        button.url == RULES["en"]["yahtzee"]
        for row in helped.reply_markup.inline_keyboard
        for button in row
        if button.url
    )


def test_direct_help_has_localized_rules_and_pages() -> None:
    panel_renderer = renderer()
    for locale in ("en", "ru"):
        for variant in Variant:
            rendered = panel_renderer.help_direct(locale, variant, 99)
            assert rendered.text and len(rendered.text) <= 4096
            assert any(
                button.url == RULES[locale]["yahtzee" if variant.yahtzee else "yatzy"]
                for row in rendered.reply_markup.inline_keyboard
                for button in row
                if button.url
            )
