from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import Chat, Message
from libyatzy import Category, Variant
from yatzybot.db import Database
from yatzybot.events import render_notice
from yatzybot.i18n import Localizer
from yatzybot.models import ActionOutcome, Lifecycle, Notice, PlayerIdentity
from yatzybot.panels import PanelManager
from yatzybot.repository import (
    get_panel,
    get_pending_outbox,
    list_dirty_panel_ids,
    save_game,
)
from yatzybot.screens import PanelRenderer
from yatzybot.service import GameService

from conftest import SequenceRandom
from test_screens import RULES


def make_bot() -> AsyncMock:
    bot = AsyncMock()
    next_id = 1

    async def send_message(chat_id: int, text: str, **kwargs: object) -> Message:
        nonlocal next_id
        message = Message(
            message_id=next_id,
            chat=Chat(id=chat_id, type="private" if chat_id > 0 else "group"),
            date=datetime.now(),
            text=text,
        )
        next_id += 1
        return message

    async def edit_message_text(
        chat_id: int, message_id: int, text: str, **kwargs: object
    ) -> Message:
        return Message(
            message_id=message_id,
            chat=Chat(id=chat_id, type="private" if chat_id > 0 else "group"),
            date=datetime.now(),
            text=text,
        )

    bot.send_message.side_effect = send_message
    bot.edit_message_text.side_effect = edit_message_text
    bot.delete_message.return_value = True
    return bot


def manager(bot: AsyncMock, service: GameService) -> PanelManager:
    localizer = Localizer()
    renderer = PanelRenderer(localizer, RULES)
    return PanelManager(bot, service, renderer, localizer)


@pytest.mark.asyncio
async def test_join_notice_precedes_replacement_panel(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 1
    joined = await service.join(-100, bob, created.game_id, created.revision)
    await panels.publish_and_deliver(joined, origin_message_id=1, force=True)
    texts = [call.kwargs["text"] for call in bot.send_message.await_args_list]
    assert "joined the game" in texts[-2]
    assert "Lobby" in texts[-1]
    bot.delete_message.assert_awaited_with(-100, 1)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == 3
    assert panel.rendered_revision == panel.desired_revision


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "ru"])
async def test_turn_order_notice_shows_rolls_ties_and_each_position(
    database: Database,
    alice: PlayerIdentity,
    bob: PlayerIdentity,
    carol: PlayerIdentity,
    locale: str,
) -> None:
    service = GameService(
        database, random_source=SequenceRandom([2, 6, 6, 4, 4, 5, 6, 1, 2])
    )
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.game_id is not None
    await service.set_chat_language(-100, locale, created.game_id)
    joined = await service.join(-100, bob, created.game_id, created.revision)
    joined = await service.join(-100, carol, created.game_id, joined.revision)
    started = await service.start(-100, alice, created.game_id, joined.revision)
    assert started.ok

    pending = await get_pending_outbox(service.database.connection, created.game_id)
    notice = next(
        notice
        for item in pending
        for notice in item.notices
        if notice.kind == "game_started"
    )
    names = {1: "Alice", 2: "Bob", 3: "Carol"}
    message = render_notice(
        notice, service.localizer.translator(locale), names, Variant.YATZY
    )

    assert "Alice: 2️⃣ · Bob: 6️⃣ · Carol: 6️⃣" in message
    assert "Bob: 4️⃣ · Carol: 4️⃣" in message
    assert "Bob: 5️⃣ · Carol: 6️⃣" in message
    assert "Alice: 1️⃣ · Bob: 2️⃣" in message
    expected_tie = {
        "en": "Tie: Bob, Carol. They roll again.",
        "ru": "Ничья: Bob, Carol. Они бросают снова.",
    }[locale]
    assert expected_tie in message
    expected_positions = {
        "en": ["Carol takes position 1", "Bob takes position 2", "Alice takes the last position"],
        "ru": ["Carol занимает позицию 1", "Bob занимает позицию 2", "Alice занимает последнюю позицию"],
    }[locale]
    assert all(expected in message for expected in expected_positions)
    second_position = {"en": "Position 2:", "ru": "Позиция 2:"}[locale]
    last_position = {
        "en": "🔚 Alice takes the last position.",
        "ru": "🔚 Alice занимает последнюю позицию.",
    }[locale]
    assert f"{expected_positions[0]}.\n\n{second_position}" in message
    assert f"{expected_positions[1]}.\n\n{last_position}" in message
    assert "Carol → Bob → Alice" in message


@pytest.mark.asyncio
async def test_dice_and_navigation_edit_in_place_without_dice_messages(
    service: GameService, alice: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel
    original_id = panel.message_id
    started = await service.start(42, alice, created.game_id, created.revision)
    assert started.ok
    await panels.deliver_outbox(created.game_id)
    sends = bot.send_message.await_count
    rolled = await service.roll(42, alice, created.game_id, started.revision)
    await panels.publish_and_deliver(rolled, origin_message_id=original_id, force=True)
    assert bot.send_message.await_count == sends
    bot.edit_message_text.assert_awaited_once()
    selected = await service.toggle_die(
        42, alice, created.game_id, rolled.revision, 0
    )
    await panels.publish_and_deliver(selected, origin_message_id=original_id)
    assert bot.edit_message_text.await_count == 2
    assert bot.send_message.await_count == sends
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id == original_id


@pytest.mark.asyncio
async def test_refresh_replaces_unchanged_panel(
    service: GameService, alice: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id is not None
    original_id = panel.message_id
    sends = bot.send_message.await_count

    refreshed = await service.navigate(42, alice, created.game_id, "refresh")
    assert refreshed.ok and refreshed.replace
    await panels.publish_and_deliver(refreshed, origin_message_id=original_id)

    assert bot.send_message.await_count == sends + 1
    bot.edit_message_text.assert_not_awaited()
    bot.delete_message.assert_awaited_once_with(42, original_id)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id not in (None, original_id)
    assert panel.rendered_revision == panel.desired_revision


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["en", "ru"])
async def test_scored_notice_contains_dice_history_and_scorecard(
    database: Database,
    alice: PlayerIdentity,
    locale: str,
) -> None:
    service = GameService(database, random_source=SequenceRandom((6,)))
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(42, alice, Variant.YATZY)
    await service.set_chat_language(42, locale, created.game_id)
    started = await service.start(42, alice, created.game_id, created.revision)
    rolled = await service.roll(
        42, alice, created.game_id, started.revision, [1, 2, 3, 4, 5]
    )
    selected = await service.toggle_die(42, alice, created.game_id, rolled.revision, 4)
    rerolled = await service.reroll(42, alice, created.game_id, selected.revision)
    scored = await service.score(
        42, alice, created.game_id, rerolled.revision, Category.CHANCE
    )

    await panels.publish_and_deliver(scored)

    history_title = {"en": "Dice history", "ru": "История бросков"}[locale]
    scorecard_title = {"en": "Scorecard", "ru": "Таблица очков"}[locale]
    texts = [call.kwargs["text"] for call in bot.send_message.await_args_list]
    notice = next(text for text in texts if history_title in text)
    assert "1. 1️⃣ 2️⃣ 3️⃣ 4️⃣ 5️⃣" in notice
    assert "2. 1️⃣ 2️⃣ 3️⃣ 4️⃣ 6️⃣" in notice
    assert scorecard_title in notice
    assert "<pre>" in notice and "</pre>" in notice
    assert {"en": "Chance", "ru": "Шанс"}[locale] in notice
    assert {"en": "Total", "ru": "Общая сумма"}[locale] in notice


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_maxi_scored_notice_contains_saved_reroll_total_and_delta(
    locale: str,
) -> None:
    notice = Notice(
        "turn_scored",
        {
            "player_id": 1,
            "category": Category.TWOS.value,
            "score": 4,
            "saved_rerolls": 1,
            "saved_reroll_delta": -1,
        },
    )
    message = render_notice(
        notice,
        Localizer().translator(locale),
        {1: "Alice"},
        Variant.MAXI_YATZY,
    )
    expected = {
        "en": "🔁 Saved reroll: 1 (-1)",
        "ru": "🔁 Сохранён 1 переброс (-1)",
    }[locale]
    assert expected in message


def test_outbox_chunks_do_not_split_monospace_blocks() -> None:
    block = "<pre>first\nsecond</pre>"
    chunks = PanelManager._chunks(["x" * 15, block], limit=20)
    assert chunks == ["x" * 15, block]


@pytest.mark.asyncio
async def test_failed_action_does_not_publish(
    service: GameService, alice: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    calls = bot.method_calls.copy()
    failed = await service.roll(42, alice, created.game_id, created.revision + 1)
    assert not failed.ok
    await panels.publish_and_deliver(failed)
    assert bot.method_calls == calls


@pytest.mark.asyncio
async def test_missing_panel_falls_back_to_new_message(
    service: GameService, alice: PlayerIdentity
) -> None:
    bot = make_bot()
    panels = manager(bot, service)
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    await panels.publish_and_deliver(created)
    await service.navigate(42, alice, created.game_id, "scores")
    original_panel = await get_panel(service.database.connection, created.game_id)
    assert original_panel
    bot.edit_message_text.side_effect = TelegramBadRequest(
        method=EditMessageText(chat_id=42, message_id=2, text="old"),
        message="Bad Request: message to edit not found",
    )
    await panels.publish(created.game_id)
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.message_id != original_panel.message_id
    assert panel.rendered_revision == panel.desired_revision


@pytest.mark.asyncio
async def test_outbox_claim_prevents_duplicate_delivery(
    service: GameService,
    alice: PlayerIdentity,
    bob: PlayerIdentity,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.game_id is not None
    await service.join(-100, bob, created.game_id, created.revision)
    bot = make_bot()
    original = get_pending_outbox
    both_read = asyncio.Event()
    reads = 0

    async def synchronized_pending(connection, game_id=None):
        nonlocal reads
        result = await original(connection, game_id)
        if game_id == created.game_id:
            reads += 1
            if reads == 2:
                both_read.set()
            await asyncio.wait_for(both_read.wait(), timeout=1)
        return result

    monkeypatch.setattr("yatzybot.panels.get_pending_outbox", synchronized_pending)
    await asyncio.gather(
        manager(bot, service).deliver_outbox(created.game_id),
        manager(bot, service).deliver_outbox(created.game_id),
    )
    texts = [call.kwargs["text"] for call in bot.send_message.await_args_list]
    assert sum("joined the game" in text for text in texts) == 1
    assert await original(service.database.connection, created.game_id) == []


@pytest.mark.asyncio
async def test_finished_dirty_panel_is_recovered(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    snapshot = await service.snapshot(created.game_id)
    assert snapshot
    snapshot.record.lifecycle = Lifecycle.FINISHED
    async with service.database.transaction() as connection:
        await save_game(connection, snapshot.record)
    assert created.game_id in await list_dirty_panel_ids(service.database.connection)
    bot = make_bot()
    panels = manager(bot, service)
    await panels.recover()
    panel = await get_panel(service.database.connection, created.game_id)
    assert panel and panel.rendered_revision == panel.desired_revision


@pytest.mark.asyncio
async def test_network_failure_is_scheduled_for_retry(
    service: GameService, alice: PlayerIdentity, bob: PlayerIdentity
) -> None:
    created = await service.create_lobby(-100, alice, Variant.YATZY)
    assert created.game_id is not None
    await service.join(-100, bob, created.game_id, created.revision)
    bot = make_bot()
    bot.send_message.side_effect = TelegramNetworkError(
        method=SendMessage(chat_id=-100, text="test"), message="network down"
    )
    await manager(bot, service).deliver_outbox(created.game_id)
    cursor = await service.database.connection.execute("SELECT * FROM outbox")
    row = await cursor.fetchone()
    assert row["status"] == "pending"
    assert row["attempts"] == 1
    assert row["available_at"] > 0
    assert "network down" in row["last_error"]
