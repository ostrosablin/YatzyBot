from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import TypeVar

from aiogram.exceptions import TelegramRetryAfter

logger = logging.getLogger(__name__)

T = TypeVar("T")


class TelegramRateLimiter:
    def __init__(
        self,
        group_limit: int = 20,
        group_window: float = 60.0,
        soft_fraction: float = 0.5,
        private_interval: float = 1.1,
        global_interval: float = 0.05,
        safety_margin: float = 0.05,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if group_limit < 0 or group_window <= 0:
            raise ValueError("Group rate limit and window are invalid")
        if not 0 < soft_fraction < 1:
            raise ValueError("Soft fraction must be between 0 and 1")
        if min(private_interval, global_interval, safety_margin) < 0:
            raise ValueError("Telegram intervals must be non-negative")
        self.group_limit = group_limit
        self.group_window = group_window
        self.soft_threshold = max(1, int(group_limit * soft_fraction))
        self.private_interval = private_interval
        self.global_interval = global_interval
        self.safety_margin = safety_margin
        self._sleep = sleep
        self._clock = clock
        self._content_locks: dict[int, asyncio.Lock] = {}
        self._control_locks: dict[int, asyncio.Lock] = {}
        self._retry_after: dict[tuple[int, bool], float] = {}
        self._history: dict[int, deque[float]] = {}
        self._next_private: dict[int, float] = {}
        self._global_lock = asyncio.Lock()
        self._next_global_request = 0.0

    async def run(
        self,
        chat_id: int,
        operation: Callable[[], Awaitable[T]],
        *,
        content: bool = True,
    ) -> T:
        locks = self._content_locks if content else self._control_locks
        lock = locks.setdefault(chat_id, asyncio.Lock())
        async with lock:
            while True:
                await self._wait(chat_id, content)
                try:
                    result = await operation()
                except TelegramRetryAfter as error:
                    delay = max(0.05, float(error.retry_after))
                    key = (chat_id, content)
                    self._retry_after[key] = max(
                        self._retry_after.get(key, 0.0),
                        self._clock() + delay,
                    )
                    logger.info(
                        "Telegram rate limit in chat %s; retrying after %.2f seconds",
                        chat_id,
                        delay,
                    )
                else:
                    if content:
                        self._record_content(chat_id)
                    return result

    async def _wait(self, chat_id: int, content: bool) -> None:
        retry_delay = self._retry_after.get((chat_id, content), 0.0) - self._clock()
        if retry_delay > 0:
            await self._sleep(retry_delay)
        if content:
            delay = (
                self._group_delay(chat_id)
                if chat_id < 0
                else self._next_private.get(chat_id, 0.0) - self._clock()
            )
            if delay > 0:
                await self._sleep(delay)
        await self._wait_global()
        if content and chat_id > 0:
            self._next_private[chat_id] = self._clock() + self.private_interval

    def _group_delay(self, chat_id: int) -> float:
        if not self.group_limit:
            return 0.0
        history = self._prune_history(chat_id)
        count = len(history)
        if not count:
            return 0.0
        now = self._clock()
        until_free = max(
            0.0,
            history[0] + self.group_window + self.safety_margin - now,
        )
        if count >= self.group_limit:
            return until_free
        if count < self.soft_threshold:
            return 0.0
        remaining = self.group_limit - count
        pressure = (count - self.soft_threshold + 1) / (
            self.group_limit - self.soft_threshold
        )
        return until_free / remaining * pressure

    def _record_content(self, chat_id: int) -> None:
        if chat_id >= 0 or not self.group_limit:
            return
        history = self._prune_history(chat_id)
        history.append(self._clock())

    def _prune_history(self, chat_id: int) -> deque[float]:
        history = self._history.setdefault(chat_id, deque())
        threshold = self._clock() - self.group_window
        while history and history[0] <= threshold:
            history.popleft()
        return history

    async def _wait_global(self) -> None:
        async with self._global_lock:
            delay = self._next_global_request - self._clock()
            if delay > 0:
                await self._sleep(delay)
            self._next_global_request = self._clock() + self.global_interval
