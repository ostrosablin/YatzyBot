from __future__ import annotations

import random
from unittest.mock import AsyncMock, call

import pytest
from libyatzy import Phase, PlayerKind, Variant
from libyatzyai import Difficulty, RandomController
from yatzybot.bot_players import bot_difficulty
from yatzybot.bot_runner import BotRunner
from yatzybot.db import Database
from yatzybot.events import render_error
from yatzybot.i18n import Localizer
from yatzybot.keyboards import Action, GameCallback
from yatzybot.models import PlayerIdentity
from yatzybot.panels import PanelManager
from yatzybot.screens import PanelRenderer
from yatzybot.service import GameService

from conftest import SequenceRandom
from test_handlers import callback_query, make_router
from test_screens import RULES, callbacks


@pytest.mark.asyncio
async def test_lobby_bot_limits_names_buttons_and_last_added_removal(
    database: Database, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    service = GameService(database, random_source=SequenceRandom(), max_bots=2)
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.game_id is not None
    first = await service.add_bot(
        -100, alice, created.game_id, created.revision, Difficulty.HARD
    )
    assert first.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    bot_id = next(
        player.player_id
        for player in snapshot.game.players
        if player.kind is PlayerKind.BOT
    )
    assert bot_difficulty(bot_id) is Difficulty.HARD
    assert snapshot.names[bot_id] == "🤖🥇 Hard"
    assert "🤖🥇 Hard" in PanelRenderer(Localizer(), RULES).render(snapshot).text

    await service.set_chat_language(-100, "ru", created.game_id)
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.names[bot_id] == "🤖🥇 Сложный"
    rendered = PanelRenderer(Localizer(), RULES, max_bots=2).render(snapshot)
    difficulty_buttons = {
        button.text
        for row in rendered.reply_markup.inline_keyboard
        for button in row
        if button.callback_data
        and GameCallback.unpack(button.callback_data).action == Action.ADD_BOT.value
    }
    assert difficulty_buttons == {"🤖🥇 Сложный", "🤖🥈 Средний", "🤖🥉 Лёгкий"}

    second = await service.add_bot(
        -100, alice, created.game_id, first.revision, Difficulty.EASY
    )
    assert second.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    bots = [player for player in snapshot.game.players if player.kind is PlayerKind.BOT]
    assert len(bots) == 2
    assert snapshot.names[bots[0].player_id] == "🤖🥇 Сложный #1"
    assert snapshot.names[bots[1].player_id] == "🤖🥉 Лёгкий #2"
    await service.set_chat_language(-100, "en", created.game_id)
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    assert snapshot.names[bots[0].player_id].endswith("#1")
    assert snapshot.names[bots[1].player_id].endswith("#2")
    limited = await service.add_bot(
        -100, alice, created.game_id, second.revision, Difficulty.MEDIUM
    )
    assert not limited.ok and limited.errors[-1].kind == "bot_limit"
    assert "2 computer players" in render_error(
        limited.errors[-1], Localizer().translator("en")
    )

    rendered = PanelRenderer(Localizer(), RULES, max_bots=2).render(snapshot)
    data = callbacks(rendered.reply_markup)
    assert not any(item.action == Action.ADD_BOT.value for item in data)
    assert any(item.action == Action.REMOVE_BOT.value for item in data)
    assert all(len(item.pack()) <= 64 for item in data)
    removed = await service.remove_bot(-100, alice, created.game_id, second.revision)
    assert removed.ok
    removed_id = bots[1].player_id
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    remaining = [player for player in snapshot.game.players if player.kind is PlayerKind.BOT]
    assert len(remaining) == 1
    assert remaining[0].player_id == bot_id
    assert snapshot.names[bot_id] == "🤖🥇 Hard"
    assert snapshot.names[removed_id] == "🤖🥉 Easy #2"

    joined = await service.join(-100, bob, created.game_id, removed.revision)
    denied = await service.add_bot(
        -100, bob, created.game_id, joined.revision, Difficulty.HARD
    )
    assert not denied.ok and denied.errors[-1].kind == "owner_only"


@pytest.mark.asyncio
async def test_zero_bot_limit_hides_lobby_controls(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, max_bots=0)
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    rendered = PanelRenderer(Localizer(), RULES, max_bots=0).render(snapshot)
    assert not any(
        item.action == Action.ADD_BOT.value
        for item in callbacks(rendered.reply_markup)
    )
    added = await service.add_bot(
        -100, alice, created.game_id, created.revision, Difficulty.HARD
    )
    assert not added.ok and added.errors[-1].kind == "bot_limit"


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_id", [-100, 42])
async def test_add_bot_callback_uses_real_service(
    service: GameService, alice: PlayerIdentity, chat_id: int
) -> None:
    created = await service.create_lobby(chat_id, alice, Variant.YATZY)
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.LOBBY
    rendered = PanelRenderer(Localizer(), RULES).render(snapshot)
    assert any(
        item.action == Action.ADD_BOT.value for item in callbacks(rendered.reply_markup)
    )
    router, panels = make_router(service)
    handler = router.callback_query.handlers[0].callback
    query = callback_query(1, chat_id)
    await handler(
        query,
        GameCallback(
            action=Action.ADD_BOT.value,
            game_id=created.game_id,
            revision=created.revision,
            value=str(int(Difficulty.MEDIUM)),
        ),
    )
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    bots = [player for player in snapshot.game.players if player.kind is PlayerKind.BOT]
    assert len(bots) == 1
    assert bot_difficulty(bots[0].player_id) is Difficulty.MEDIUM
    started = await service.start(
        chat_id, alice, created.game_id, snapshot.record.revision
    )
    assert started.ok
    panels.publish_and_deliver.assert_awaited()


@pytest.mark.asyncio
async def test_runner_finishes_bot_turn_and_recovers_after_restart(
    database: Database, alice: PlayerIdentity
) -> None:
    service = GameService(database, random_source=SequenceRandom((1, 6)))
    panels = AsyncMock(spec=PanelManager)
    runner = BotRunner(
        service,
        panels,
        controllers={
            difficulty: RandomController(rng=random.Random(20))
            for difficulty in Difficulty
        },
        action_delay=0,
    )
    created = await service.create_lobby(-100, alice, Variant.FORCED_YATZY)
    added = await service.add_bot(
        -100, alice, created.game_id, created.revision, Difficulty.HARD
    )
    started = await service.start(-100, alice, created.game_id, added.revision)
    assert started.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.current_player.kind is PlayerKind.BOT
    await runner.run_game(created.game_id)
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    bot = next(player for player in snapshot.game.players if player.kind is PlayerKind.BOT)
    assert bot.scorecard.filled_count == 1
    assert snapshot.game.current_player.player_id == alice.user_id
    assert panels.publish_and_deliver.await_count > 0

    rolled = await service.roll(
        -100, alice, created.game_id, snapshot.record.revision, [1, 2, 3, 4, 5]
    )
    rolled_snapshot = await service.snapshot(created.game_id)
    assert rolled_snapshot
    scored = await service.score(
        -100,
        alice,
        created.game_id,
        rolled.revision,
        rolled_snapshot.game.score_options(alice.user_id)[0].category,
    )
    assert scored.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.current_player.kind is PlayerKind.BOT
    await runner.recover()
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    restored_bot = snapshot.game.player_map[bot.player_id]
    assert restored_bot.scorecard.filled_count == 2
    assert snapshot.game.phase is Phase.AWAITING_ROLL
    assert snapshot.game.current_player.player_id == alice.user_id


@pytest.mark.asyncio
async def test_runner_waits_after_every_bot_action(
    database: Database,
    alice: PlayerIdentity,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = GameService(database, random_source=SequenceRandom((1, 6)))
    panels = AsyncMock(spec=PanelManager)
    runner = BotRunner(
        service,
        panels,
        controllers={
            difficulty: RandomController(rng=random.Random(20))
            for difficulty in Difficulty
        },
        action_delay=5,
    )
    sleep = AsyncMock()
    monkeypatch.setattr("yatzybot.bot_runner.asyncio.sleep", sleep)
    created = await service.create_lobby(-100, alice, Variant.FORCED_YATZY)
    added = await service.add_bot(
        -100, alice, created.game_id, created.revision, Difficulty.HARD
    )
    started = await service.start(-100, alice, created.game_id, added.revision)
    assert started.ok

    await runner.run_game(created.game_id)

    assert panels.publish_and_deliver.await_count >= 2
    assert sleep.await_args_list == [call(5.0)] * panels.publish_and_deliver.await_count
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.current_player.player_id == alice.user_id


@pytest.mark.asyncio
async def test_bot_difficulty_survives_database_restart(
    tmp_path, alice: PlayerIdentity
) -> None:
    path = str(tmp_path / "bots.db")
    database = Database(path)
    await database.connect()
    service = GameService(database)
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    added = await service.add_bot(
        -100, alice, created.game_id, created.revision, Difficulty.MEDIUM
    )
    assert added.ok
    await database.close()

    database = Database(path)
    await database.connect()
    try:
        restored = GameService(database)
        snapshot = await restored.snapshot(created.game_id)
        assert snapshot
        bot = next(player for player in snapshot.game.players if player.kind is PlayerKind.BOT)
        assert bot_difficulty(bot.player_id) is Difficulty.MEDIUM
        assert snapshot.names[bot.player_id] == "🤖🥈 Medium"
    finally:
        await database.close()


@pytest.mark.asyncio
async def test_last_human_leaving_finishes_game_even_with_active_bots(
    database: Database, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    service = GameService(database, random_source=SequenceRandom((1, 2, 6)))
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    joined = await service.join(-100, bob, created.game_id, created.revision)
    added = await service.add_bot(
        -100, alice, created.game_id, joined.revision, Difficulty.HARD
    )
    started = await service.start(-100, alice, created.game_id, added.revision)
    assert started.ok

    await service.navigate(-100, alice, created.game_id, "confirm", "leave")
    first_left = await service.confirm(
        -100, alice, created.game_id, started.revision
    )
    assert first_left.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase.active
    assert snapshot.game.owner_id == bob.user_id
    assert any(player.kind is PlayerKind.BOT and player.active for player in snapshot.game.players)

    await service.navigate(-100, bob, created.game_id, "confirm", "leave")
    last_left = await service.confirm(
        -100, bob, created.game_id, first_left.revision
    )
    assert last_left.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.FINISHED
    assert any(player.kind is PlayerKind.BOT and player.active for player in snapshot.game.players)
    assert await service.active_bot_game_ids() == []


@pytest.mark.asyncio
async def test_owner_leaving_lobby_cancels_it_with_bots(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    added = await service.add_bot(
        -100, alice, created.game_id, created.revision, Difficulty.HARD
    )
    await service.navigate(-100, alice, created.game_id, "confirm", "leave")
    left = await service.confirm(-100, alice, created.game_id, added.revision)
    assert left.ok
    snapshot = await service.snapshot(created.game_id)
    assert snapshot and snapshot.game.phase is Phase.CANCELLED
    assert await service.active_bot_game_ids() == []
