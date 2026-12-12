from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Lifecycle(StrEnum):
    LOBBY = "lobby"
    ACTIVE = "active"
    FINISHED = "finished"
    CANCELLED = "cancelled"


class Screen(StrEnum):
    GAME = "game"
    SCORES = "scores"
    SCORECARD = "scorecard"
    SCORING = "scoring"
    HELP = "help"
    CONFIRM = "confirm"


@dataclass(slots=True)
class PlayerIdentity:
    user_id: int
    full_name: str
    username: str | None = None

    @classmethod
    def from_aiogram(cls, user: Any) -> PlayerIdentity:
        return cls(user.id, user.full_name, user.username)


@dataclass(slots=True)
class UiState:
    screen: Screen = Screen.GAME
    page: int = 0
    player_id: int | None = None
    return_screen: Screen | None = None
    confirm_action: str | None = None
    confirm_target: str | None = None

    def serialize(self) -> dict[str, Any]:
        return {
            "screen": self.screen.value,
            "page": self.page,
            "player_id": self.player_id,
            "return_screen": self.return_screen.value if self.return_screen else None,
            "confirm_action": self.confirm_action,
            "confirm_target": self.confirm_target,
        }

    @classmethod
    def deserialize(cls, data: dict[str, Any]) -> UiState:
        return cls(
            screen=Screen(data.get("screen", Screen.GAME.value)),
            page=max(0, data.get("page", 0)),
            player_id=data.get("player_id"),
            return_screen=(
                Screen(data["return_screen"]) if data.get("return_screen") else None
            ),
            confirm_action=data.get("confirm_action"),
            confirm_target=data.get("confirm_target"),
        )


@dataclass(slots=True)
class GameRecord:
    game_id: int
    chat_id: int
    engine_data: dict[str, Any]
    lifecycle: Lifecycle
    revision: int
    engine_version: str
    created_at: float
    updated_at: float


@dataclass(slots=True)
class PanelRecord:
    game_id: int
    chat_id: int
    message_id: int | None
    view: UiState
    desired_revision: int = 1
    rendered_revision: int = 0
    content_hash: str | None = None


@dataclass(slots=True)
class Notice:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OutboxRecord:
    outbox_id: int
    game_id: int
    chat_id: int
    notices: list[Notice]
    attempts: int
    available_at: float


@dataclass(slots=True)
class ActionOutcome:
    ok: bool
    game_id: int | None
    revision: int = 0
    changed: bool = False
    errors: list[Notice] = field(default_factory=list)
    replace: bool = False
