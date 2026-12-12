from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import TypeAlias

from libyatzy import Category, Phase, YatzyGame
from libyatzy.scoreboard import ScoreResult


@dataclass(frozen=True, slots=True)
class RollAction:
    pass


@dataclass(frozen=True, slots=True)
class RerollAction:
    indices: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ScoreAction:
    category: Category


Action: TypeAlias = RollAction | RerollAction | ScoreAction


def legal_actions(game: YatzyGame) -> list[Action]:
    if game.phase is Phase.AWAITING_ROLL:
        return [RollAction()]
    if game.phase is not Phase.AWAITING_ACTION:
        return []
    player = game.current_player
    actions: list[Action] = [
        ScoreAction(option.category)
        for option in player.scorecard.score_options(game.hand or ())
    ]
    if game.can_reroll(player.player_id):
        assert game.hand is not None
        for size in range(1, len(game.hand) + 1):
            actions.extend(
                RerollAction(indices)
                for indices in combinations(range(len(game.hand)), size)
            )
    return actions


def apply_action(
    game: YatzyGame,
    action: Action,
    player_id: int | None = None,
) -> tuple[int, ...] | ScoreResult | None:
    actor = game.current_player.player_id if player_id is None else player_id
    if isinstance(action, RollAction):
        return game.roll(actor)
    if isinstance(action, RerollAction):
        return game.reroll(actor, action.indices)
    if isinstance(action, ScoreAction):
        return game.score(actor, action.category)
    raise TypeError(f"Unsupported action: {action!r}")


def clone_game(game: YatzyGame) -> YatzyGame:
    return YatzyGame.deserialize(game.serialize())
