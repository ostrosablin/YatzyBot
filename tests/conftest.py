from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest
from yatzybot.db import Database
from yatzybot.models import PlayerIdentity
from yatzybot.service import GameService


class SequenceRandom:
    def __init__(self, values: list[int] | tuple[int, ...] = ()) -> None:
        self.values: Iterator[int] = iter(values)
        self.fallback = 1
        self.next_fallback = 1

    def randint(self, lower: int, upper: int) -> int:
        try:
            value = next(self.values)
        except StopIteration:
            value = self.next_fallback
            self.next_fallback = self.next_fallback % 6 + 1
        assert lower <= value <= upper
        return value


@pytest.fixture
def random_source() -> SequenceRandom:
    return SequenceRandom()


@pytest.fixture
async def database() -> AsyncIterator[Database]:
    db = Database(":memory:")
    await db.connect()
    try:
        yield db
    finally:
        await db.close()


@pytest.fixture
def service(database: Database) -> GameService:
    return GameService(database, random_source=SequenceRandom())


@pytest.fixture
def alice() -> PlayerIdentity:
    return PlayerIdentity(1, "Alice", "alice")


@pytest.fixture
def bob() -> PlayerIdentity:
    return PlayerIdentity(2, "Bob", "bob")


@pytest.fixture
def carol() -> PlayerIdentity:
    return PlayerIdentity(3, "Carol", "carol")
