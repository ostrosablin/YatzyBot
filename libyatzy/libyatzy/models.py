from __future__ import annotations

from enum import StrEnum


class Variant(StrEnum):
    YATZY = "yatzy"
    YAHTZEE = "yahtzee"
    FORCED_YATZY = "forced"
    MAXI_YATZY = "maxi"
    FORCED_MAXI_YATZY = "forced_maxi"

    @property
    def yahtzee(self) -> bool:
        return self is Variant.YAHTZEE

    @property
    def forced(self) -> bool:
        return self in (Variant.FORCED_YATZY, Variant.FORCED_MAXI_YATZY)

    @property
    def maxi(self) -> bool:
        return self in (Variant.MAXI_YATZY, Variant.FORCED_MAXI_YATZY)

    @property
    def dice_count(self) -> int:
        return 6 if self.maxi else 5

    @property
    def round_count(self) -> int:
        if self.yahtzee:
            return 13
        return 20 if self.maxi else 15


class Phase(StrEnum):
    LOBBY = "lobby"
    AWAITING_ROLL = "awaiting_roll"
    AWAITING_ACTION = "awaiting_action"
    FINISHED = "finished"
    CANCELLED = "cancelled"

    @property
    def active(self) -> bool:
        return self in (Phase.AWAITING_ROLL, Phase.AWAITING_ACTION)

    @property
    def ended(self) -> bool:
        return self in (Phase.FINISHED, Phase.CANCELLED)


class PlayerKind(StrEnum):
    HUMAN = "human"
    BOT = "bot"
