from __future__ import annotations

import secrets
from typing import Protocol


class RandomSource(Protocol):
    def randint(self, lower: int, upper: int) -> int: ...


class SecureRandomSource:
    def randint(self, lower: int, upper: int) -> int:
        return lower + secrets.randbelow(upper - lower + 1)
