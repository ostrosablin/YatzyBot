from __future__ import annotations

import json
import math
from dataclasses import dataclass
from time import time
from typing import Any, Callable, Sequence

from .errors import ErrorCode, GameError
from .events import EventKind, GameEvent
from .models import Phase, PlayerKind, Variant
from .rng import RandomSource, SecureRandomSource
from .rules import Category, validate_dice
from .scoreboard import Scorecard, ScoreOption, ScoreResult


@dataclass(slots=True)
class Player:
    player_id: int
    scorecard: Scorecard
    kind: PlayerKind = PlayerKind.HUMAN
    active: bool = True
    saved_rerolls: int = 0

    def serialize(self) -> dict[str, Any]:
        return {
            "player_id": self.player_id,
            "kind": self.kind.value,
            "active": self.active,
            "saved_rerolls": self.saved_rerolls,
            "scorecard": self.scorecard.serialize(),
        }

    @classmethod
    def deserialize(cls, variant: Variant, data: dict[str, Any]) -> Player:
        saved = data.get("saved_rerolls", 0)
        if isinstance(saved, bool) or not isinstance(saved, int) or saved < 0:
            raise ValueError("Saved rerolls must be a non-negative integer")
        player_id = data["player_id"]
        if isinstance(player_id, bool) or not isinstance(player_id, int):
            raise ValueError("Player IDs must be integers")
        active = data.get("active", True)
        if not isinstance(active, bool):
            raise ValueError("Player activity must be boolean")
        return cls(
            player_id=player_id,
            kind=PlayerKind(data.get("kind", PlayerKind.HUMAN.value)),
            active=active,
            saved_rerolls=saved,
            scorecard=Scorecard.deserialize(variant, data["scorecard"]),
        )


@dataclass(frozen=True, slots=True)
class Standing:
    place: int
    player_id: int
    score: int


class YatzyGame:
    SCHEMA_VERSION = 2
    BASE_REROLLS = 2

    def __init__(
        self,
        owner_id: int,
        variant: Variant | str = Variant.YATZY,
        *,
        timeout: float = 1800,
        random_source: RandomSource | None = None,
        clock: Callable[[], float] = time,
    ) -> None:
        if isinstance(owner_id, bool) or not isinstance(owner_id, int):
            raise ValueError("Owner ID must be an integer")
        if timeout <= 0:
            raise ValueError("Inactivity timeout must be positive")
        self.variant = Variant(variant)
        self.timeout = float(timeout)
        self.owner_id = owner_id
        self.players = [self._make_player(owner_id)]
        self.current_index = 0
        self.phase = Phase.LOBBY
        self.round = 1
        self.hand: tuple[int, ...] | None = None
        self.dice_history: list[tuple[int, ...]] = []
        self.reroll_selection: set[int] = set()
        self.rerolls_used = 0
        self.last_activity = clock()
        self._clock = clock
        self._random = random_source or SecureRandomSource()
        self._events: list[GameEvent] = []
        self._emit(EventKind.GAME_CREATED, owner_id, {"variant": self.variant.value})

    def _make_player(
        self, player_id: int, kind: PlayerKind = PlayerKind.HUMAN
    ) -> Player:
        return Player(player_id, Scorecard(self.variant), kind)

    @property
    def player_map(self) -> dict[int, Player]:
        return {player.player_id: player for player in self.players}

    @property
    def current_player(self) -> Player:
        return self.players[self.current_index]

    @property
    def active_players(self) -> list[Player]:
        return [player for player in self.players if player.active]

    @property
    def is_finished(self) -> bool:
        return self.phase is Phase.FINISHED

    @property
    def remaining_base_rerolls(self) -> int:
        return max(0, self.BASE_REROLLS - self.rerolls_used)

    def can_reroll(self, player_id: int | None = None) -> bool:
        player = self.current_player if player_id is None else self.player_map.get(player_id)
        if player is None or self.phase is not Phase.AWAITING_ACTION:
            return False
        return self.remaining_base_rerolls > 0 or (
            self.variant.maxi and player.saved_rerolls > 0
        )

    @property
    def standings(self) -> list[Standing]:
        ordered = sorted(
            self.players,
            key=lambda player: (-player.scorecard.total, player.player_id),
        )
        result: list[Standing] = []
        previous_score: int | None = None
        place = 0
        for index, player in enumerate(ordered, start=1):
            if player.scorecard.total != previous_score:
                place = index
                previous_score = player.scorecard.total
            result.append(Standing(place, player.player_id, player.scorecard.total))
        return result

    def _emit(
        self,
        kind: EventKind,
        player_id: int | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        self._events.append(GameEvent(kind, player_id, data or {}))

    def drain_events(self) -> list[GameEvent]:
        events = self._events
        self._events = []
        return events

    def _touch(self) -> None:
        self.last_activity = self._clock()

    def _player(self, player_id: int) -> Player:
        player = self.player_map.get(player_id)
        if player is None:
            raise GameError(ErrorCode.NOT_IN_GAME, player_id=player_id)
        return player

    def _active_player(self, player_id: int) -> Player:
        player = self._player(player_id)
        if not player.active:
            raise GameError(ErrorCode.PLAYER_NOT_ACTIVE, player_id=player_id)
        return player

    def _turn_player(self, player_id: int, phase: Phase) -> Player:
        player = self._active_player(player_id)
        if self.phase is not phase:
            raise GameError(
                ErrorCode.WRONG_STATE,
                expected=phase.value,
                actual=self.phase.value,
            )
        if self.current_player is not player:
            raise GameError(
                ErrorCode.NOT_YOUR_TURN,
                expected_player=self.current_player.player_id,
            )
        return player

    def _require_owner_or_timeout(self, player_id: int) -> None:
        self._active_player(player_id)
        if player_id == self.owner_id:
            return
        remaining = self.timeout - (self._clock() - self.last_activity)
        if remaining > 0:
            raise GameError(
                ErrorCode.OWNER_ONLY,
                seconds=max(0, math.ceil(remaining)),
            )

    def join(
        self, player_id: int, kind: PlayerKind | str = PlayerKind.HUMAN
    ) -> Player:
        if self.phase is not Phase.LOBBY:
            raise GameError(ErrorCode.GAME_IN_PROGRESS)
        if player_id in self.player_map:
            raise GameError(ErrorCode.ALREADY_IN_GAME, player_id=player_id)
        player = self._make_player(player_id, PlayerKind(kind))
        self.players.append(player)
        self._touch()
        self._emit(
            EventKind.PLAYER_JOINED,
            player_id,
            {"kind": player.kind.value},
        )
        return player

    def _decide_turn_order(self) -> tuple[list[int], list[dict[str, int]]]:
        if len(self.players) == 1:
            return [self.players[0].player_id], []
        remaining = self.players.copy()
        order: list[int] = []
        rolls: list[dict[str, int]] = []
        attempts = 0
        while remaining:
            if len(remaining) == 1:
                order.append(remaining.pop().player_id)
                continue
            contenders = remaining.copy()
            while len(contenders) > 1:
                attempts += 1
                if attempts > 1000:
                    raise RuntimeError("Turn order did not resolve after 1000 rolls")
                values = {
                    player.player_id: self._random.randint(1, 6)
                    for player in contenders
                }
                rolls.extend(
                    {"player_id": player_id, "value": value}
                    for player_id, value in values.items()
                )
                highest = max(values.values())
                contenders = [
                    player
                    for player in contenders
                    if values[player.player_id] == highest
                ]
            winner = contenders[0]
            order.append(winner.player_id)
            remaining.remove(winner)
        return order, rolls

    def start(self, player_id: int) -> None:
        self._active_player(player_id)
        if self.phase is not Phase.LOBBY:
            raise GameError(
                ErrorCode.WRONG_STATE,
                expected=Phase.LOBBY.value,
                actual=self.phase.value,
            )
        if player_id != self.owner_id:
            self._require_owner_or_timeout(player_id)
        order, rolls = self._decide_turn_order()
        player_map = self.player_map
        self.players = [player_map[player_id] for player_id in order]
        self.current_index = 0
        self.round = 1
        self.phase = Phase.AWAITING_ROLL
        self._reset_hand()
        self._touch()
        self._emit(
            EventKind.GAME_STARTED,
            player_id,
            {
                "turn_order": order,
                "order_rolls": rolls,
                "variant": self.variant.value,
            },
        )
        self._emit(
            EventKind.TURN_STARTED,
            self.current_player.player_id,
            {"round": self.round},
        )

    def _reset_hand(self) -> None:
        self.hand = None
        self.dice_history = []
        self.reroll_selection.clear()
        self.rerolls_used = 0

    def roll(
        self, player_id: int, dice: Sequence[int] | None = None
    ) -> tuple[int, ...]:
        self._turn_player(player_id, Phase.AWAITING_ROLL)
        values = (
            tuple(self._random.randint(1, 6) for _ in range(self.variant.dice_count))
            if dice is None
            else validate_dice(dice, self.variant)
        )
        self.hand = tuple(sorted(validate_dice(values, self.variant)))
        self.dice_history = [self.hand]
        self.reroll_selection.clear()
        self.rerolls_used = 0
        self.phase = Phase.AWAITING_ACTION
        self._touch()
        self._emit(
            EventKind.DICE_ROLLED,
            player_id,
            {"dice": list(self.hand), "reroll": 0},
        )
        return self.hand

    def _validate_indices(self, indices: Sequence[int]) -> tuple[int, ...]:
        if self.hand is None:
            raise GameError(
                ErrorCode.WRONG_STATE,
                expected=Phase.AWAITING_ACTION.value,
                actual=self.phase.value,
            )
        values = tuple(indices)
        if not values:
            raise GameError(ErrorCode.NO_SELECTION)
        if len(set(values)) != len(values) or any(
            isinstance(index, bool)
            or not isinstance(index, int)
            or index not in range(len(self.hand))
            for index in values
        ):
            raise GameError(ErrorCode.INVALID_DICE, dice_count=len(self.hand))
        return values

    def toggle_die(self, player_id: int, index: int) -> bool:
        self._turn_player(player_id, Phase.AWAITING_ACTION)
        if not self.can_reroll(player_id):
            raise GameError(ErrorCode.NO_REROLLS)
        self._validate_indices((index,))
        if index in self.reroll_selection:
            self.reroll_selection.remove(index)
            selected = False
        else:
            self.reroll_selection.add(index)
            selected = True
        self._touch()
        return selected

    def select_all(self, player_id: int) -> None:
        self._turn_player(player_id, Phase.AWAITING_ACTION)
        if not self.can_reroll(player_id):
            raise GameError(ErrorCode.NO_REROLLS)
        assert self.hand is not None
        self.reroll_selection = set(range(len(self.hand)))
        self._touch()

    def clear_selection(self, player_id: int) -> None:
        self._turn_player(player_id, Phase.AWAITING_ACTION)
        self.reroll_selection.clear()
        self._touch()

    def reroll(
        self, player_id: int, indices: Sequence[int] | None = None
    ) -> tuple[int, ...]:
        player = self._turn_player(player_id, Phase.AWAITING_ACTION)
        if not self.can_reroll(player_id):
            raise GameError(ErrorCode.NO_REROLLS)
        selected = (
            tuple(sorted(self.reroll_selection))
            if indices is None
            else self._validate_indices(indices)
        )
        if not selected:
            raise GameError(ErrorCode.NO_SELECTION)
        assert self.hand is not None
        hand = list(self.hand)
        for index in selected:
            hand[index] = self._random.randint(1, 6)
        if self.remaining_base_rerolls:
            self.rerolls_used += 1
        else:
            player.saved_rerolls -= 1
        self.hand = tuple(sorted(validate_dice(hand, self.variant)))
        self.dice_history.append(self.hand)
        self.reroll_selection.clear()
        self._touch()
        self._emit(
            EventKind.DICE_ROLLED,
            player_id,
            {
                "dice": list(self.hand),
                "reroll": self.rerolls_used,
                "saved_rerolls": player.saved_rerolls,
            },
        )
        return self.hand

    def score_options(self, player_id: int) -> list[ScoreOption]:
        player = self._turn_player(player_id, Phase.AWAITING_ACTION)
        assert self.hand is not None
        return player.scorecard.score_options(self.hand)

    def score(
        self, player_id: int, category: Category | str
    ) -> ScoreResult:
        player = self._turn_player(player_id, Phase.AWAITING_ACTION)
        assert self.hand is not None
        try:
            category = Category(category)
        except ValueError as error:
            raise GameError(ErrorCode.UNKNOWN_ACTION) from error
        result = player.scorecard.commit(self.hand, category)
        saved_reroll_delta = 0
        if self.variant.maxi:
            player.saved_rerolls += self.remaining_base_rerolls
            saved_spent = max(0, len(self.dice_history) - 1 - self.BASE_REROLLS)
            saved_reroll_delta = self.remaining_base_rerolls - saved_spent
        self._touch()
        self._emit(
            EventKind.TURN_SCORED,
            player_id,
            {
                "category": result.category.value,
                "score": result.score,
                "upper_bonus": result.upper_bonus,
                "yahtzee_bonus": result.yahtzee_bonus,
                "total": result.total,
                "saved_rerolls": player.saved_rerolls,
                "saved_reroll_delta": saved_reroll_delta,
                "dice_history": [list(hand) for hand in self.dice_history],
                "scorecard": player.scorecard.serialize(),
            },
        )
        if all(item.scorecard.filled for item in self.players):
            self.phase = Phase.FINISHED
            self.reroll_selection.clear()
            self._emit(
                EventKind.GAME_FINISHED,
                player_id,
                {
                    "completed": True,
                    "standings": [
                        {
                            "place": standing.place,
                            "player_id": standing.player_id,
                            "score": standing.score,
                        }
                        for standing in self.standings
                    ],
                },
            )
        else:
            self._advance_turn()
        return result

    def _advance_turn(self) -> None:
        previous_index = self.current_index
        for offset in range(1, len(self.players) + 1):
            index = (previous_index + offset) % len(self.players)
            if self.players[index].active:
                self.current_index = index
                break
        else:
            raise RuntimeError("Cannot advance a game without active players")
        if self.current_index <= previous_index:
            self.round += 1
        self._reset_hand()
        self.phase = Phase.AWAITING_ROLL
        self._touch()
        self._emit(
            EventKind.TURN_STARTED,
            self.current_player.player_id,
            {"round": self.round},
        )

    def leave(self, player_id: int, *, initiator_id: int | None = None) -> None:
        player = self._active_player(player_id)
        initiator_id = player_id if initiator_id is None else initiator_id
        was_current = self.phase.active and self.current_player is player
        if self.phase is Phase.LOBBY:
            self._touch()
            if player_id == self.owner_id:
                self.phase = Phase.CANCELLED
                self._emit(
                    EventKind.PLAYER_LEFT,
                    player_id,
                    {"initiator_id": initiator_id, "during_game": False},
                )
                self._emit(
                    EventKind.GAME_FINISHED,
                    player_id,
                    {"completed": False, "cancelled": True, "standings": []},
                )
                return
            self.players.remove(player)
            self._emit(
                EventKind.PLAYER_LEFT,
                player_id,
                {"initiator_id": initiator_id, "during_game": False},
            )
            return
        if not self.phase.active:
            raise GameError(
                ErrorCode.WRONG_STATE,
                expected=Phase.AWAITING_ROLL.value,
                actual=self.phase.value,
            )
        player.active = False
        player.scorecard.zero_unfilled()
        self._touch()
        self._emit(
            EventKind.PLAYER_LEFT,
            player_id,
            {"initiator_id": initiator_id, "during_game": True},
        )
        remaining_humans = [
            item
            for item in self.active_players
            if item.kind is PlayerKind.HUMAN
        ]
        if self.owner_id == player_id and remaining_humans:
            old_owner = self.owner_id
            self.owner_id = remaining_humans[0].player_id
            self._emit(
                EventKind.OWNER_CHANGED,
                self.owner_id,
                {"old_id": old_owner, "new_id": self.owner_id},
            )
        if not remaining_humans or all(
            item.scorecard.filled for item in self.players
        ):
            self.phase = Phase.FINISHED
            self.reroll_selection.clear()
            self._emit(
                EventKind.GAME_FINISHED,
                player_id,
                {
                    "completed": False,
                    "cancelled": False,
                    "standings": [
                        {
                            "place": standing.place,
                            "player_id": standing.player_id,
                            "score": standing.score,
                        }
                        for standing in self.standings
                    ],
                },
            )
        elif was_current:
            self._advance_turn()

    def kick(self, initiator_id: int, target_id: int) -> None:
        self._active_player(initiator_id)
        self._active_player(target_id)
        if initiator_id == target_id:
            self.leave(initiator_id)
            return
        self._require_owner_or_timeout(initiator_id)
        player = self.player_map[target_id]
        if self.phase.active and self.current_player is player:
            self.leave(target_id, initiator_id=initiator_id)
            return
        if self.phase is Phase.LOBBY:
            self.leave(target_id, initiator_id=initiator_id)
            return
        player.active = False
        player.scorecard.zero_unfilled()
        self._touch()
        self._emit(
            EventKind.PLAYER_LEFT,
            target_id,
            {"initiator_id": initiator_id, "during_game": True},
        )
        remaining_humans = [
            item
            for item in self.active_players
            if item.kind is PlayerKind.HUMAN
        ]
        if self.owner_id == target_id and remaining_humans:
            old_owner = self.owner_id
            self.owner_id = remaining_humans[0].player_id
            self._emit(
                EventKind.OWNER_CHANGED,
                self.owner_id,
                {"old_id": old_owner, "new_id": self.owner_id},
            )
        if not remaining_humans:
            self.phase = Phase.FINISHED
            self._emit(
                EventKind.GAME_FINISHED,
                initiator_id,
                {"completed": False, "cancelled": False, "standings": []},
            )

    def cancel(self, player_id: int) -> None:
        if self.phase.ended:
            raise GameError(ErrorCode.WRONG_STATE, actual=self.phase.value)
        self._require_owner_or_timeout(player_id)
        self.phase = Phase.CANCELLED
        self.reroll_selection.clear()
        self._touch()
        self._emit(
            EventKind.GAME_FINISHED,
            player_id,
            {
                "completed": False,
                "cancelled": True,
                "standings": [
                    {
                        "place": standing.place,
                        "player_id": standing.player_id,
                        "score": standing.score,
                    }
                    for standing in self.standings
                ],
            },
        )

    def serialize(self) -> dict[str, Any]:
        return {
            "schema_version": self.SCHEMA_VERSION,
            "variant": self.variant.value,
            "owner_id": self.owner_id,
            "phase": self.phase.value,
            "players": [player.serialize() for player in self.players],
            "current_index": self.current_index,
            "round": self.round,
            "hand": None if self.hand is None else list(self.hand),
            "dice_history": [list(hand) for hand in self.dice_history],
            "reroll_selection": sorted(self.reroll_selection),
            "rerolls_used": self.rerolls_used,
            "last_activity": self.last_activity,
            "timeout": self.timeout,
            "events": [event.serialize() for event in self._events],
        }

    def to_json(self) -> str:
        return json.dumps(self.serialize(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(
        cls,
        payload: str,
        *,
        random_source: RandomSource | None = None,
        clock: Callable[[], float] = time,
    ) -> YatzyGame:
        return cls.deserialize(
            json.loads(payload), random_source=random_source, clock=clock
        )

    @classmethod
    def deserialize(
        cls,
        data: dict[str, Any],
        *,
        random_source: RandomSource | None = None,
        clock: Callable[[], float] = time,
    ) -> YatzyGame:
        if data.get("schema_version") not in (1, cls.SCHEMA_VERSION):
            raise ValueError("Unsupported libyatzy save version")
        game = cls.__new__(cls)
        game.variant = Variant(data["variant"])
        game.players = [
            Player.deserialize(game.variant, player) for player in data["players"]
        ]
        if not game.players or len(game.player_map) != len(game.players):
            raise ValueError("A game needs a non-empty, unique player list")
        game.owner_id = data["owner_id"]
        if game.owner_id not in game.player_map:
            raise ValueError("The owner must be in the player list")
        game.phase = Phase(data["phase"])
        game.current_index = data["current_index"]
        if (
            isinstance(game.current_index, bool)
            or not isinstance(game.current_index, int)
            or game.current_index not in range(len(game.players))
        ):
            raise ValueError("Current player index is invalid")
        game.round = data["round"]
        if (
            isinstance(game.round, bool)
            or not isinstance(game.round, int)
            or game.round < 1
        ):
            raise ValueError("Round must be a positive integer")
        hand = data["hand"]
        game.hand = (
            None
            if hand is None
            else tuple(sorted(validate_dice(hand, game.variant)))
        )
        if game.phase is Phase.AWAITING_ACTION and game.hand is None:
            raise ValueError("An actionable turn needs dice")
        if game.phase in (Phase.LOBBY, Phase.AWAITING_ROLL) and game.hand is not None:
            raise ValueError("Dice are not valid before a roll")
        serialized_history = data.get("dice_history")
        if serialized_history is None:
            game.dice_history = [] if game.hand is None else [game.hand]
        else:
            if not isinstance(serialized_history, list):
                raise ValueError("Dice history must be a list")
            game.dice_history = [
                tuple(sorted(validate_dice(hand, game.variant)))
                for hand in serialized_history
            ]
            if game.hand is None and game.dice_history:
                raise ValueError("Dice history requires a rolled hand")
            if game.hand is not None and (
                not game.dice_history or game.dice_history[-1] != game.hand
            ):
                raise ValueError("Dice history must end with the current hand")
        serialized_selection = data.get("reroll_selection", [])
        if not isinstance(serialized_selection, list) or any(
            isinstance(index, bool) or not isinstance(index, int)
            for index in serialized_selection
        ):
            raise ValueError("Selected dice must be integer positions")
        game.reroll_selection = set(serialized_selection)
        if len(game.reroll_selection) != len(serialized_selection):
            raise ValueError("Selected dice must be unique")
        if game.hand is None and game.reroll_selection:
            raise ValueError("Cannot select dice before rolling")
        if game.hand is not None and any(
            index not in range(len(game.hand)) for index in game.reroll_selection
        ):
            raise ValueError("Selected die index is invalid")
        game.rerolls_used = data.get("rerolls_used", 0)
        if (
            isinstance(game.rerolls_used, bool)
            or not isinstance(game.rerolls_used, int)
            or game.rerolls_used not in range(cls.BASE_REROLLS + 1)
        ):
            raise ValueError("Invalid reroll count")
        game.timeout = float(data["timeout"])
        game.last_activity = float(data["last_activity"])
        if (
            game.timeout <= 0
            or not math.isfinite(game.timeout)
            or not math.isfinite(game.last_activity)
        ):
            raise ValueError("Invalid timing state")
        if game.phase.active and not game.current_player.active:
            raise ValueError("The current player must be active")
        game._clock = clock
        game._random = random_source or SecureRandomSource()
        game._events = [GameEvent.deserialize(event) for event in data.get("events", [])]
        return game
