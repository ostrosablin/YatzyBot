from __future__ import annotations

from libyatzy import Category, Phase, Variant, YatzyGame
from libyatzyai import (
    RerollAction,
    RollAction,
    ScoreAction,
    apply_action,
    clone_game,
    legal_actions,
)

from conftest import SequenceRandom


def started_game() -> YatzyGame:
    game = YatzyGame(1, Variant.YATZY, random_source=SequenceRandom())
    game.start(1)
    return game


def test_action_adapter_covers_roll_reroll_and_score() -> None:
    game = started_game()
    assert legal_actions(game) == [RollAction()]
    apply_action(game, RollAction())
    actions = legal_actions(game)
    assert sum(isinstance(action, ScoreAction) for action in actions) == 15
    assert sum(isinstance(action, RerollAction) for action in actions) == 31
    apply_action(game, RerollAction((0, 2)))
    assert game.rerolls_used == 1
    result = apply_action(game, ScoreAction(Category.CHANCE))
    assert result is not None
    assert game.phase is Phase.AWAITING_ROLL


def test_clone_is_independent_and_legal_actions_stop_at_game_end() -> None:
    game = started_game()
    clone = clone_game(game)
    clone.roll(1)
    assert game.hand is None
    assert clone.hand is not None
    game.cancel(1)
    assert legal_actions(game) == []
