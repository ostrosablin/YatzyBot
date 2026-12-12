from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class EventKind(StrEnum):
    GAME_CREATED = "game_created"
    PLAYER_JOINED = "player_joined"
    GAME_STARTED = "game_started"
    TURN_STARTED = "turn_started"
    DICE_ROLLED = "dice_rolled"
    TURN_SCORED = "turn_scored"
    PLAYER_LEFT = "player_left"
    OWNER_CHANGED = "owner_changed"
    GAME_FINISHED = "game_finished"


@dataclass(frozen=True, slots=True)
class GameEvent:
    kind: EventKind
    player_id: int | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def serialize(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "player_id": self.player_id,
            "data": self.data,
        }

    @classmethod
    def deserialize(cls, data: dict[str, Any]) -> GameEvent:
        return cls(EventKind(data["kind"]), data.get("player_id"), data.get("data", {}))
