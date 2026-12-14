from __future__ import annotations

from pathlib import Path

import pytest
from libyatzy import Category, Phase, PlayerKind, Variant
from yatzybot.db import Database
from yatzybot.events import render_notice
from yatzybot.models import Lifecycle, PlayerIdentity, Screen
from yatzybot.repository import get_active_game, get_pending_outbox
from yatzybot.service import GameService

from conftest import SequenceRandom


async def active_revision(service: GameService, game_id: int) -> int:
    snapshot = await service.snapshot(game_id)
    assert snapshot is not None
    return snapshot.record.revision


@pytest.mark.asyncio
async def test_group_lobby_join_start_and_stale_rejection(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.ok and created.game_id is not None
    assert created.replace
    duplicate = await service.create_lobby(-100, bob, Variant.YAHTZEE)
    assert not duplicate.ok and duplicate.errors[-1].kind == "game_in_progress"
    joined = await service.join(-100, bob, created.game_id, created.revision)
    assert joined.ok and joined.revision == created.revision + 1
    stale = await service.roll(-100, alice, created.game_id, created.revision)
    assert not stale.ok and stale.errors[-1].kind == "stale"
    started = await service.start(-100, alice, created.game_id, joined.revision)
    assert started.ok and started.replace
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.AWAITING_ROLL
    assert set(snapshot.names.values()) == {"Alice", "Bob"}
    assert await get_pending_outbox(service.database.connection, created.game_id)


@pytest.mark.asyncio
async def test_private_lobby_can_start_solo_and_roll_natively(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, "yatzy")
    assert created.ok and created.game_id is not None
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.LOBBY
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    rolled = await service.roll(
        42, alice, created.game_id, started.revision, [3, 1, 2, 1, 6]
    )
    assert rolled.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.hand == (1, 1, 2, 3, 6)
    selected = await service.toggle_die(
        42, alice, created.game_id, rolled.revision, 1
    )
    assert selected.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.reroll_selection == {1}
    rerolled = await service.reroll(42, alice, created.game_id, selected.revision)
    assert rerolled.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.rerolls_used == 1
    assert snapshot.game.reroll_selection == set()


@pytest.mark.asyncio
async def test_failed_action_does_not_change_saved_state(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    before = await service.snapshot(created.game_id)
    assert before
    failed = await service.roll(
        42, bob, created.game_id, created.revision, [1, 2, 3, 4, 5]
    )
    assert not failed.ok and failed.errors[-1].kind == "not_in_game"
    after = await service.snapshot(created.game_id)
    assert after and after.record.engine_data == before.record.engine_data
    assert after.record.revision == before.record.revision


@pytest.mark.asyncio
async def test_solo_game_can_finish_and_be_replaced(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.FORCED_YATZY)
    assert created.game_id is not None
    game_id = created.game_id
    started = await service.start(42, alice, game_id, created.revision)
    assert started.ok
    revision = started.revision
    for _ in range(Variant.FORCED_YATZY.round_count):
        rolled = await service.roll(42, alice, game_id, revision, [1, 2, 3, 4, 5])
        assert rolled.ok, rolled.errors
        snapshot = await service.snapshot(game_id)
        assert snapshot
        option = snapshot.game.score_options(1)[0]
        scored = await service.score(
            42, alice, game_id, rolled.revision, option.category
        )
        assert scored.ok, scored.errors
        revision = scored.revision
    snapshot = await service.snapshot(game_id)
    assert snapshot and snapshot.record.lifecycle is Lifecycle.FINISHED
    assert snapshot.game.phase is Phase.FINISHED
    assert await service.active_snapshot(42) is None
    recreated = await service.create_lobby(42, alice, Variant.YAHTZEE)
    assert recreated.ok and recreated.game_id != game_id


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "ru"])
async def test_forced_move_is_automatic_after_last_reroll(
    service: GameService, alice: PlayerIdentity, locale: str
) -> None:
    created = await service.create_lobby(42, alice, Variant.FORCED_YATZY)
    assert created.game_id is not None
    await service.set_chat_language(42, locale, created.game_id)
    started = await service.start(42, alice, created.game_id, created.revision)
    rolled = await service.roll(
        42, alice, created.game_id, started.revision, [1, 2, 3, 4, 5]
    )
    selected = await service.select_all(42, alice, created.game_id, rolled.revision)
    rerolled = await service.reroll(42, alice, created.game_id, selected.revision)
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.AWAITING_ACTION
    assert snapshot.game.players[0].scorecard.filled_count == 0

    selected = await service.select_all(42, alice, created.game_id, rerolled.revision)
    automatic = await service.reroll(42, alice, created.game_id, selected.revision)

    assert automatic.ok and automatic.replace
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.AWAITING_ROLL
    assert snapshot.game.players[0].scorecard.filled_count == 1
    pending = await get_pending_outbox(service.database.connection, created.game_id)
    notices = pending[-1].notices
    assert [notice.kind for notice in notices[:2]] == [
        "automatic_move",
        "turn_scored",
    ]
    message = render_notice(
        notices[0],
        service.localizer.translator(locale),
        snapshot.names,
        Variant.FORCED_YATZY,
    )
    expected = {
        "en": "only one valid move",
        "ru": "только один ход",
    }[locale]
    assert expected in message
    assert "automatically" in message if locale == "en" else "автоматически" in message


@pytest.mark.asyncio
async def test_last_reroll_does_not_auto_score_when_multiple_moves_remain(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    rolled = await service.roll(
        42, alice, created.game_id, started.revision, [1, 2, 3, 4, 5]
    )
    revision = rolled.revision
    for _ in range(2):
        selected = await service.select_all(42, alice, created.game_id, revision)
        rerolled = await service.reroll(42, alice, created.game_id, selected.revision)
        revision = rerolled.revision
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.AWAITING_ACTION
    assert snapshot.game.players[0].scorecard.filled_count == 0
    pending = await get_pending_outbox(service.database.connection, created.game_id)
    assert all(
        notice.kind != "automatic_move"
        for item in pending
        for notice in item.notices
    )


@pytest.mark.asyncio
async def test_restart_restores_midturn_state_and_pending_outbox(
    tmp_path: Path, alice: PlayerIdentity
) -> None:
    path = str(tmp_path / "yatzy.db")
    database = Database(path)
    await database.connect()
    service = GameService(database, random_source=SequenceRandom())
    created = await service.create_lobby(42, alice, Variant.MAXI_YATZY)
    assert created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    rolled = await service.roll(42, alice, created.game_id, started.revision)
    assert rolled.ok
    await service.toggle_die(42, alice, created.game_id, rolled.revision, 2)
    await database.close()

    database = Database(path)
    await database.connect()
    try:
        restored_service = GameService(database, random_source=SequenceRandom())
        snapshot = await restored_service.snapshot(created.game_id)
        assert snapshot and snapshot.game.hand is not None
        assert snapshot.game.reroll_selection == {2}
        assert snapshot.game.variant is Variant.MAXI_YATZY
        pending = await get_pending_outbox(database.connection, created.game_id)
        assert pending
        rerolled = await restored_service.reroll(
            42, alice, created.game_id, snapshot.record.revision
        )
        assert rerolled.ok
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_navigation_scorecards_confirmations_and_language(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    shown = await service.navigate(42, alice, created.game_id, "scores")
    assert shown.ok
    card = await service.navigate(42, alice, created.game_id, "scorecard", "1")
    assert card.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.panel.view.screen is Screen.SCORECARD
    helped = await service.navigate(42, alice, created.game_id, "help")
    assert helped.ok
    backed = await service.navigate(42, alice, created.game_id, "back")
    assert backed.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.panel.view.screen is Screen.SCORECARD
    changed = await service.set_chat_language(42, "ru", created.game_id)
    assert changed == created.game_id
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.locale == "ru"
    initialized = await service.initialize_chat(42, "en")
    assert initialized == "ru"


@pytest.mark.asyncio
async def test_zero_score_confirmation_executes_selected_category(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    rolled = await service.roll(42, alice, created.game_id, started.revision, [6] * 5)
    assert rolled.ok
    chosen = await service.navigate(
        42, alice, created.game_id, "confirm", "score.on"
    )
    assert chosen.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.panel.view.confirm_target == "on"
    confirmed = await service.confirm(42, alice, created.game_id, rolled.revision)
    assert confirmed.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.players[0].scorecard.scores[Category.ONES] == 0


@pytest.mark.asyncio
async def test_bot_membership_is_ready_for_future_controllers(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.game_id is not None
    bot = PlayerIdentity(99, "Computer")
    joined = await service.join(
        -100, bot, created.game_id, created.revision, kind=PlayerKind.BOT
    )
    assert joined.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.player_map[99].kind is PlayerKind.BOT
    started = await service.start(-100, alice, created.game_id, joined.revision)
    assert started.ok
    assert await service.active_bot_game_ids() == [created.game_id]
