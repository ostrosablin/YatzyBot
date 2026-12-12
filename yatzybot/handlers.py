from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from aiogram import Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from libyatzy import Variant

from .events import render_error
from .i18n import SUPPORTED_LOCALES, Localizer, Translator
from .keyboards import Action, GameCallback
from .models import ActionOutcome, Notice, PlayerIdentity
from .panels import PanelManager
from .screens import RenderedPanel
from .service import GameService


logger = logging.getLogger(__name__)


class BotTurnRunner(Protocol):
    async def run_game(self, game_id: int) -> None: ...


NAVIGATION_ACTIONS = {
    Action.GAME: "game",
    Action.SCORES: "scores",
    Action.SCORECARD: "scorecard",
    Action.SCORING: "scoring",
    Action.PAGE: "page",
    Action.BACK: "back",
    Action.HELP_PAGE: "help_page",
    Action.CONFIRM: "confirm",
    Action.CONFIRM_NO: "confirm_cancel",
    Action.REFRESH: "refresh",
}


def create_router(
    service: GameService,
    panels: PanelManager,
    localizer: Localizer,
    bot_runner: BotTurnRunner | None = None,
) -> Router:
    router = Router()

    async def translator(chat_id: int, language_code: str | None = None) -> Translator:
        locale = await service.initialize_chat(chat_id, language_code)
        return localizer.translator(locale)

    async def answer(message: Message, text: str, **kwargs: Any) -> None:
        operation: Callable[[], Awaitable[Any]] = lambda: message.answer(text, **kwargs)
        await panels.rate_limiter.run(message.chat.id, operation)

    async def edit_direct(message: Message, rendered: RenderedPanel) -> None:
        await panels.rate_limiter.run(
            message.chat.id,
            lambda: panels.bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=message.message_id,
                text=rendered.text,
                reply_markup=rendered.reply_markup,
                parse_mode=ParseMode.HTML,
            ),
            content=False,
        )

    async def delete_direct(message: Message) -> None:
        await panels.rate_limiter.run(
            message.chat.id,
            lambda: panels.bot.delete_message(message.chat.id, message.message_id),
            content=False,
        )

    async def show_main(message: Message) -> None:
        locale = await service.initialize_chat(
            message.chat.id,
            message.from_user.language_code if message.from_user else None,
        )
        active = await service.active_snapshot(message.chat.id)
        if active is not None:
            outcome = ActionOutcome(
                True,
                active.record.game_id,
                active.record.revision,
                True,
                replace=True,
            )
            await panels.publish_and_deliver(
                outcome, origin_message_id=message.message_id, force=True
            )
            return
        rendered = panels.renderer.main(locale, private=message.chat.type == "private")
        await answer(
            message,
            rendered.text,
            reply_markup=rendered.reply_markup,
            parse_mode=ParseMode.HTML,
        )

    @router.message(CommandStart())
    @router.message(Command("status"))
    async def start(message: Message) -> None:
        await show_main(message)

    @router.message(Command("help"))
    async def help_command(message: Message) -> None:
        tr = await translator(
            message.chat.id,
            message.from_user.language_code if message.from_user else None,
        )
        active = await service.active_snapshot(message.chat.id)
        if active is not None and message.from_user is not None:
            outcome = await service.navigate(
                message.chat.id,
                PlayerIdentity.from_aiogram(message.from_user),
                active.record.game_id,
                "help",
            )
            await panels.publish_and_deliver(outcome, force=True)
            return
        rendered = panels.renderer.help_direct(tr.locale)
        await answer(
            message,
            rendered.text,
            reply_markup=rendered.reply_markup,
            parse_mode=ParseMode.HTML,
        )

    @router.message(Command("language"))
    async def language_command(message: Message) -> None:
        tr = await translator(
            message.chat.id,
            message.from_user.language_code if message.from_user else None,
        )
        active = await service.active_snapshot(message.chat.id)
        rendered = panels.renderer.language(
            tr.locale, None if active is None else active.record
        )
        await answer(
            message,
            rendered.text,
            reply_markup=rendered.reply_markup,
            parse_mode=ParseMode.HTML,
        )

    async def finish(
        query: CallbackQuery,
        outcome: ActionOutcome,
        origin_message_id: int,
        locale: str,
    ) -> None:
        names: dict[int, str] = {}
        if outcome.game_id is not None:
            snapshot = await service.snapshot(outcome.game_id)
            if snapshot is not None:
                names = snapshot.names
        error_text = (
            render_error(outcome.errors[-1], localizer.translator(locale), names)
            if outcome.errors
            else None
        )
        try:
            await panels.publish_and_deliver(
                outcome, origin_message_id, force=True
            )
        except TelegramAPIError:
            logger.exception("Could not publish game panel %s", outcome.game_id)
            error_text = localizer.translator(locale).gettext(
                "The game was saved, but the panel could not be updated. Use /status."
            )
        try:
            await query.answer(error_text, show_alert=error_text is not None)
        except TelegramBadRequest:
            pass
        if (
            bot_runner is not None
            and outcome.ok
            and outcome.changed
            and outcome.game_id is not None
        ):
            await bot_runner.run_game(outcome.game_id)

    @router.callback_query(GameCallback.filter())
    async def callback(query: CallbackQuery, callback_data: GameCallback) -> None:
        if not isinstance(query.message, Message) or query.from_user is None:
            await query.answer()
            return
        message = query.message
        chat_id = message.chat.id
        private = message.chat.type == "private"
        locale = await service.initialize_chat(chat_id, query.from_user.language_code)
        identity = PlayerIdentity.from_aiogram(query.from_user)
        try:
            action = Action(callback_data.action)
        except ValueError:
            outcome = ActionOutcome(
                False, callback_data.game_id or None, errors=[Notice("unknown_action")]
            )
            await finish(query, outcome, message.message_id, locale)
            return
        game_id = callback_data.game_id
        revision = callback_data.revision
        value = callback_data.value

        if action == Action.LANGUAGE:
            snapshot = await service.snapshot(game_id) if game_id else None
            if snapshot is not None and snapshot.record.chat_id != chat_id:
                snapshot = None
            rendered = panels.renderer.language(
                locale, None if snapshot is None else snapshot.record
            )
            await edit_direct(message, rendered)
            await query.answer()
            return

        if action == Action.SET_LANGUAGE:
            if value not in SUPPORTED_LOCALES:
                outcome = ActionOutcome(
                    False, game_id or None, errors=[Notice("unknown_action")]
                )
                await finish(query, outcome, message.message_id, locale)
                return
            active_id = await service.set_chat_language(chat_id, value, game_id)
            if active_id is not None:
                snapshot = await service.snapshot(active_id)
                if (
                    snapshot is None
                    or snapshot.panel.message_id == message.message_id
                ):
                    outcome = ActionOutcome(
                        True,
                        active_id,
                        snapshot.record.revision if snapshot else revision,
                        True,
                    )
                    await finish(query, outcome, message.message_id, value)
                    return
                await panels.publish(active_id)
                try:
                    await delete_direct(message)
                except TelegramAPIError:
                    logger.info("Could not delete language menu %s", message.message_id)
                await query.answer()
                return
            rendered = panels.renderer.main(value, private)
            await edit_direct(message, rendered)
            await query.answer()
            return

        if action in (Action.MAIN, Action.NEW_MENU):
            rendered = panels.renderer.main(locale, private)
            if action == Action.NEW_MENU:
                await answer(
                    message,
                    rendered.text,
                    reply_markup=rendered.reply_markup,
                    parse_mode=ParseMode.HTML,
                )
            else:
                await edit_direct(message, rendered)
            await query.answer()
            return

        if not game_id:
            if action == Action.CREATE:
                outcome = await service.create_lobby(chat_id, identity, value)
            elif action == Action.HELP:
                rendered = panels.renderer.help_direct(locale, Variant.YATZY)
                await edit_direct(message, rendered)
                await query.answer()
                return
            elif action == Action.HELP_PAGE:
                try:
                    page = int(value or 0)
                except ValueError:
                    outcome = ActionOutcome(
                        False, None, errors=[Notice("unknown_action")]
                    )
                else:
                    rendered = panels.renderer.help_direct(
                        locale, Variant.YATZY, page
                    )
                    await edit_direct(message, rendered)
                    await query.answer()
                    return
            else:
                outcome = ActionOutcome(False, None, errors=[Notice("unknown_action")])
            await finish(query, outcome, message.message_id, locale)
            return

        if action == Action.HELP:
            outcome = await service.navigate(chat_id, identity, game_id, "help")
        elif action == Action.JOIN:
            outcome = await service.join(chat_id, identity, game_id, revision)
        elif action == Action.ADD_BOT:
            try:
                difficulty = int(value)
            except ValueError:
                outcome = ActionOutcome(
                    False, game_id, revision, errors=[Notice("unknown_action")]
                )
            else:
                outcome = await service.add_bot(
                    chat_id, identity, game_id, revision, difficulty
                )
        elif action == Action.REMOVE_BOT:
            outcome = await service.remove_bot(
                chat_id, identity, game_id, revision
            )
        elif action == Action.START:
            outcome = await service.start(chat_id, identity, game_id, revision)
        elif action == Action.ROLL:
            outcome = await service.roll(chat_id, identity, game_id, revision)
        elif action == Action.DIE:
            try:
                index = int(value)
            except ValueError:
                outcome = ActionOutcome(
                    False, game_id, revision, errors=[Notice("invalid_dice")]
                )
            else:
                outcome = await service.toggle_die(
                    chat_id, identity, game_id, revision, index
                )
        elif action == Action.ALL:
            outcome = await service.select_all(chat_id, identity, game_id, revision)
        elif action == Action.CLEAR:
            outcome = await service.clear_selection(chat_id, identity, game_id, revision)
        elif action == Action.REROLL:
            outcome = await service.reroll(chat_id, identity, game_id, revision)
        elif action == Action.SCORE:
            outcome = await service.score(chat_id, identity, game_id, revision, value)
        elif action == Action.CONFIRM_YES:
            outcome = await service.confirm(chat_id, identity, game_id, revision)
        elif action in NAVIGATION_ACTIONS:
            outcome = await service.navigate(
                chat_id,
                identity,
                game_id,
                NAVIGATION_ACTIONS[action],
                value,
            )
        else:
            outcome = ActionOutcome(
                False, game_id, revision, errors=[Notice("unknown_action")]
            )
        await finish(query, outcome, message.message_id, locale)

    return router
