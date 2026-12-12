from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from aiogram import Router
from aiogram.types import CallbackQuery, Chat, Message, User
from libyatzy import Phase, Variant
from yatzybot.handlers import create_router
from yatzybot.i18n import Localizer
from yatzybot.keyboards import Action, GameCallback
from yatzybot.models import PlayerIdentity
from yatzybot.panels import PanelManager
from yatzybot.screens import PanelRenderer
from yatzybot.service import GameService
from yatzybot.telegram_limits import TelegramRateLimiter

from test_screens import RULES


def outgoing_message(message_id: int, chat_id: int = -100) -> Message:
    return Message(
        message_id=message_id,
        chat=Chat(id=chat_id, type="private" if chat_id > 0 else "group"),
        date=datetime.now(),
        text="",
    )


def make_router(service: GameService) -> tuple[Router, AsyncMock]:
    localizer = Localizer()
    panels = AsyncMock(spec=PanelManager)
    panels.renderer = PanelRenderer(localizer, RULES)
    panels.bot = AsyncMock()
    panels.rate_limiter = TelegramRateLimiter(
        group_limit=0, private_interval=0, global_interval=0
    )
    return create_router(service, panels, localizer), panels


def callback_query(user_id: int, chat_id: int = -100) -> CallbackQuery:
    query = AsyncMock(spec=CallbackQuery)
    query.message = outgoing_message(77, chat_id)
    query.from_user = User(id=user_id, is_bot=False, first_name=f"User {user_id}")
    query.answer = AsyncMock()
    return query


@pytest.mark.asyncio
async def test_start_shows_inline_variant_menu(service: GameService) -> None:
    router, _ = make_router(service)
    handler = next(
        item for item in router.message.handlers if item.callback.__name__ == "start"
    ).callback
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=42, type="private")
    message.from_user = User(
        id=1, is_bot=False, first_name="Alice", language_code="en"
    )
    message.message_id = 1
    message.answer = AsyncMock()
    await handler(message)
    call = message.answer.await_args
    assert call and "YatzyBot" in call.args[0]
    actions = [
        GameCallback.unpack(button.callback_data).action
        for row in call.kwargs["reply_markup"].inline_keyboard
        for button in row
        if button.callback_data
    ]
    assert actions.count(Action.CREATE.value) == 5


@pytest.mark.asyncio
async def test_create_and_roll_callbacks_drive_real_game(
    service: GameService,
) -> None:
    router, panels = make_router(service)
    handler = router.callback_query.handlers[0].callback
    query = callback_query(1, 42)
    await handler(
        query,
        GameCallback(action=Action.CREATE.value, value=Variant.YATZY.value),
    )
    snapshot = await service.active_snapshot(42)
    assert snapshot and snapshot.game.phase is Phase.LOBBY
    panels.publish_and_deliver.assert_awaited()
    await handler(
        query,
        GameCallback(
            action=Action.START.value,
            game_id=snapshot.record.game_id,
            revision=snapshot.record.revision,
        ),
    )
    snapshot = await service.active_snapshot(42)
    assert snapshot and snapshot.game.phase is Phase.AWAITING_ROLL
    await handler(
        query,
        GameCallback(
            action=Action.ROLL.value,
            game_id=snapshot.record.game_id,
            revision=snapshot.record.revision,
        ),
    )
    snapshot = await service.active_snapshot(42)
    assert snapshot and snapshot.game.hand is not None
    assert snapshot.game.hand == tuple(sorted(snapshot.game.hand))
    query.answer.assert_awaited()


@pytest.mark.asyncio
async def test_non_member_gets_localized_alert_without_mutation(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    router, _ = make_router(service)
    handler = router.callback_query.handlers[0].callback
    query = callback_query(2, 42)
    await handler(
        query,
        GameCallback(
            action=Action.ROLL.value,
            game_id=created.game_id,
            revision=created.revision,
        ),
    )
    answer = query.answer.await_args
    assert answer and "not in this game" in answer.args[0]
    assert answer.kwargs["show_alert"]
    snapshot = await service.active_snapshot(42)
    assert snapshot and snapshot.game.hand is None


@pytest.mark.asyncio
async def test_language_and_direct_help_callbacks_edit_message(
    service: GameService,
) -> None:
    router, panels = make_router(service)
    handler = router.callback_query.handlers[0].callback
    query = callback_query(1, 42)
    await handler(query, GameCallback(action=Action.LANGUAGE.value))
    await handler(query, GameCallback(action=Action.SET_LANGUAGE.value, value="ru"))
    await handler(query, GameCallback(action=Action.HELP.value))
    await handler(query, GameCallback(action=Action.HELP_PAGE.value, value="1"))
    assert panels.bot.edit_message_text.await_count == 4
    locale = await service.initialize_chat(42, None)
    assert locale == "ru"
    query.answer.assert_awaited()


@pytest.mark.asyncio
async def test_help_command_navigates_existing_panel(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    router, panels = make_router(service)
    handler = next(
        item for item in router.message.handlers if item.callback.__name__ == "help_command"
    ).callback
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=42, type="private")
    message.from_user = User(id=1, is_bot=False, first_name="Alice")
    message.message_id = 10
    await handler(message)
    snapshot = await service.active_snapshot(42)
    assert snapshot and snapshot.panel.view.screen.value == "help"
    panels.publish_and_deliver.assert_awaited_once()


@pytest.mark.asyncio
async def test_active_language_command_updates_game_and_closes_direct_menu(
    service: GameService, alice: PlayerIdentity
) -> None:
    created = await service.create_lobby(42, alice, Variant.YATZY)
    assert created.game_id is not None
    router, panels = make_router(service)
    command = next(
        item
        for item in router.message.handlers
        if item.callback.__name__ == "language_command"
    ).callback
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=42, type="private")
    message.from_user = User(id=1, is_bot=False, first_name="Alice")
    message.answer = AsyncMock()
    await command(message)
    callback = router.callback_query.handlers[0].callback
    query = callback_query(1, 42)
    await callback(
        query,
        GameCallback(
            action=Action.SET_LANGUAGE.value,
            game_id=created.game_id,
            revision=created.revision,
            value="ru",
        ),
    )
    panels.publish.assert_awaited_once_with(created.game_id)
    panels.bot.delete_message.assert_awaited_once_with(42, 77)
    assert await service.initialize_chat(42, None) == "ru"


@pytest.mark.asyncio
async def test_malformed_direct_help_page_returns_alert(
    service: GameService,
) -> None:
    router, panels = make_router(service)
    handler = router.callback_query.handlers[0].callback
    query = callback_query(1, 42)
    await handler(query, GameCallback(action=Action.HELP_PAGE.value, value="bad"))
    answer = query.answer.await_args
    assert answer and answer.kwargs["show_alert"]
    panels.bot.edit_message_text.assert_not_called()


@pytest.mark.asyncio
async def test_new_game_from_results_opens_fresh_menu(
    service: GameService,
) -> None:
    router, panels = make_router(service)
    handler = router.callback_query.handlers[0].callback
    query = callback_query(1, 42)
    message = AsyncMock(spec=Message)
    message.chat = Chat(id=42, type="private")
    message.message_id = 77
    message.answer = AsyncMock()
    query.message = message
    await handler(query, GameCallback(action=Action.NEW_MENU.value))
    message.answer.assert_awaited_once()
    panels.bot.edit_message_text.assert_not_called()
    query.answer.assert_awaited_once()
