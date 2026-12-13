from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Iterable

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import Message

from .events import render_notice
from .i18n import Localizer
from .models import ActionOutcome
from .repository import (
    claim_outbox,
    get_panel,
    get_pending_outbox,
    list_dirty_panel_ids,
    mark_outbox_sent,
    pause_outbox,
    release_outbox_claim,
    resume_chat_outbox,
    save_panel,
    schedule_outbox_retry,
)
from .screens import PanelRenderer, RenderedPanel
from .service import GameService
from .telegram_limits import TelegramRateLimiter


logger = logging.getLogger(__name__)

OUTBOX_CLAIM_LEASE = 300.0


class PanelManager:
    def __init__(
        self,
        bot: Bot,
        service: GameService,
        renderer: PanelRenderer,
        localizer: Localizer,
        rate_limiter: TelegramRateLimiter | None = None,
    ) -> None:
        self.bot = bot
        self.service = service
        self.renderer = renderer
        self.localizer = localizer
        self.rate_limiter = rate_limiter or TelegramRateLimiter(
            group_limit=0, private_interval=0, global_interval=0
        )
        self.database = service.database
        self._locks: dict[int, asyncio.Lock] = {}
        self._paused_chats: set[int] = set()

    def _lock(self, game_id: int) -> asyncio.Lock:
        return self._locks.setdefault(game_id, asyncio.Lock())

    @staticmethod
    def _hash(rendered: RenderedPanel) -> str:
        payload = rendered.text + rendered.reply_markup.model_dump_json()
        return hashlib.sha256(payload.encode()).hexdigest()

    @staticmethod
    def _cannot_edit(error: TelegramBadRequest) -> bool:
        message = str(error).lower()
        return any(
            reason in message
            for reason in (
                "message to edit not found",
                "message can't be edited",
                "message not found",
                "message_id_invalid",
                "message to be edited not found",
            )
        )

    async def publish(
        self,
        game_id: int,
        origin_message_id: int | None = None,
        *,
        force: bool = False,
        replace: bool = False,
    ) -> None:
        async with self._lock(game_id):
            snapshot = await self.service.snapshot(game_id)
            if snapshot is None:
                return
            if force:
                self._paused_chats.discard(snapshot.record.chat_id)
            if snapshot.record.chat_id in self._paused_chats:
                return
            panel = snapshot.panel
            rendered = self.renderer.render(snapshot)
            content_hash = self._hash(rendered)
            if replace:
                old_message_ids = {
                    message_id
                    for message_id in (panel.message_id, origin_message_id)
                    if message_id is not None
                }
                try:
                    replacement_id = await self._send(panel.chat_id, rendered)
                except TelegramForbiddenError:
                    self._paused_chats.add(panel.chat_id)
                    return
                await self._mark_delivered(
                    game_id,
                    replacement_id,
                    panel.desired_revision,
                    content_hash,
                )
                for old_message_id in old_message_ids - {replacement_id}:
                    try:
                        await self.rate_limiter.run(
                            panel.chat_id,
                            lambda: self.bot.delete_message(
                                panel.chat_id, old_message_id
                            ),
                            content=False,
                        )
                    except TelegramAPIError as error:
                        logger.info(
                            "Could not delete superseded panel %s in chat %s: %s",
                            old_message_id,
                            error,
                        )
                return
            if (
                panel.message_id is not None
                and panel.content_hash == content_hash
                and panel.desired_revision == panel.rendered_revision
            ):
                return
            if panel.content_hash == content_hash and panel.message_id is not None:
                await self._mark_rendered(game_id, panel.desired_revision, content_hash)
                return
            target_id = panel.message_id or origin_message_id
            delivered_id: int | None = None
            try:
                if target_id is not None:
                    try:
                        await self.rate_limiter.run(
                            panel.chat_id,
                            lambda: self.bot.edit_message_text(
                                text=rendered.text,
                                chat_id=panel.chat_id,
                                message_id=target_id,
                                reply_markup=rendered.reply_markup,
                                parse_mode=ParseMode.HTML,
                            ),
                            content=False,
                        )
                        delivered_id = target_id
                    except TelegramBadRequest as error:
                        if "message is not modified" in str(error).lower():
                            delivered_id = target_id
                        elif self._cannot_edit(error):
                            delivered_id = await self._send(panel.chat_id, rendered)
                        else:
                            raise
                else:
                    delivered_id = await self._send(panel.chat_id, rendered)
            except TelegramForbiddenError:
                self._paused_chats.add(panel.chat_id)
                return
            if delivered_id is not None:
                await self._mark_delivered(
                    game_id, delivered_id, panel.desired_revision, content_hash
                )

    async def _send(self, chat_id: int, rendered: RenderedPanel) -> int:
        message = await self.rate_limiter.run(
            chat_id,
            lambda: self.bot.send_message(
                chat_id=chat_id,
                text=rendered.text,
                reply_markup=rendered.reply_markup,
                parse_mode=ParseMode.HTML,
            ),
        )
        return message.message_id

    async def _mark_delivered(
        self,
        game_id: int,
        message_id: int,
        expected_revision: int,
        content_hash: str,
    ) -> None:
        async with self.database.transaction() as connection:
            panel = await get_panel(connection, game_id)
            if panel is None:
                return
            panel.message_id = message_id
            if panel.desired_revision == expected_revision:
                panel.rendered_revision = expected_revision
                panel.content_hash = content_hash
            await save_panel(connection, panel)

    async def _mark_rendered(
        self, game_id: int, revision: int, content_hash: str
    ) -> None:
        async with self.database.transaction() as connection:
            panel = await get_panel(connection, game_id)
            if panel is None:
                return
            if panel.desired_revision == revision:
                panel.rendered_revision = revision
                panel.content_hash = content_hash
            await save_panel(connection, panel)

    async def publish_and_deliver(
        self,
        outcome: ActionOutcome,
        origin_message_id: int | None = None,
        *,
        force: bool = False,
    ) -> None:
        if outcome.game_id is None or not outcome.changed:
            return
        if force:
            snapshot = await self.service.snapshot(outcome.game_id)
            if snapshot is not None:
                self._paused_chats.discard(snapshot.record.chat_id)
                async with self.database.transaction() as connection:
                    await resume_chat_outbox(connection, snapshot.record.chat_id)
        await self.deliver_outbox(outcome.game_id)
        await self.publish(
            outcome.game_id,
            origin_message_id,
            force=force,
            replace=outcome.replace,
        )

    @staticmethod
    def _chunks(lines: Iterable[str], limit: int = 3500) -> list[str]:
        chunks: list[str] = []
        current = ""
        for rendered in lines:
            units: list[str] = []
            pre_block: list[str] | None = None
            for line in rendered.splitlines():
                if pre_block is not None:
                    pre_block.append(line)
                    if "</pre>" in line:
                        units.append("\n".join(pre_block))
                        pre_block = None
                elif "<pre>" in line and "</pre>" not in line:
                    pre_block = [line]
                else:
                    units.append(line)
            if pre_block is not None:
                units.append("\n".join(pre_block))
            for unit in units:
                candidate = unit if not current else f"{current}\n{unit}"
                if len(candidate) > limit and current:
                    chunks.append(current)
                    current = unit
                else:
                    current = candidate
        if current:
            chunks.append(current)
        return chunks

    async def deliver_outbox(self, game_id: int) -> None:
        async with self._lock(game_id):
            await self._deliver_outbox(game_id)

    async def _deliver_outbox(self, game_id: int) -> None:
        snapshot = await self.service.snapshot(game_id)
        if snapshot is None or snapshot.record.chat_id in self._paused_chats:
            return
        translator = self.localizer.translator(snapshot.locale)
        pending = await get_pending_outbox(self.database.connection, game_id)
        for item in pending:
            async with self.database.transaction() as connection:
                claimed = await claim_outbox(
                    connection, item.outbox_id, OUTBOX_CLAIM_LEASE
                )
            if not claimed:
                continue
            lines = [
                render_notice(
                    notice, translator, snapshot.names, snapshot.game.variant
                )
                for notice in item.notices
            ]
            try:
                for chunk in self._chunks(lines):
                    await self.rate_limiter.run(
                        item.chat_id,
                        lambda: self.bot.send_message(
                            chat_id=item.chat_id,
                            text=chunk,
                            parse_mode=ParseMode.HTML,
                        ),
                    )
            except asyncio.CancelledError:
                async with self.database.transaction() as connection:
                    await release_outbox_claim(connection, item.outbox_id)
                raise
            except TelegramRetryAfter as error:
                await self._retry(item.outbox_id, error.retry_after, str(error))
                return
            except TelegramNetworkError as error:
                await self._retry(item.outbox_id, min(60, 2**item.attempts), str(error))
                return
            except TelegramForbiddenError as error:
                self._paused_chats.add(item.chat_id)
                await self._pause(item.outbox_id, str(error))
                return
            except TelegramBadRequest as error:
                await self._pause(item.outbox_id, str(error))
                return
            async with self.database.transaction() as connection:
                await mark_outbox_sent(connection, item.outbox_id)

    async def _retry(self, outbox_id: int, delay: float, error: str) -> None:
        async with self.database.transaction() as connection:
            await schedule_outbox_retry(connection, outbox_id, delay, error)

    async def _pause(self, outbox_id: int, error: str) -> None:
        async with self.database.transaction() as connection:
            await pause_outbox(connection, outbox_id, error)

    async def recover(self) -> None:
        connection = self.database.connection
        game_ids = set(await list_dirty_panel_ids(connection))
        game_ids.update(item.game_id for item in await get_pending_outbox(connection))
        for game_id in sorted(game_ids):
            try:
                await self.deliver_outbox(game_id)
                await self.publish(game_id)
            except (TelegramAPIError, asyncio.CancelledError) as error:
                if isinstance(error, asyncio.CancelledError):
                    raise
                logger.warning("Could not recover game panel %s: %s", game_id, error)

    async def recovery_loop(self) -> None:
        while True:
            await self.recover()
            await asyncio.sleep(15)
