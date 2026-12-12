from __future__ import annotations

import random
from dataclasses import dataclass
from enum import IntEnum

from libyatzy import Phase, ScoreOption, YatzyGame

from .actions import Action, RerollAction, RollAction, ScoreAction
from .dice import Dice, add_die, dice_space
from .evaluation import PositionEvaluator


class Difficulty(IntEnum):
    VERY_EASY = 1
    EASY = 2
    MEDIUM = 3
    HARD = 4
    VERY_HARD = 5


@dataclass(frozen=True, slots=True)
class RankedAction:
    action: Action
    equity: float


def _action_key(action: Action) -> tuple[int, tuple[int, ...], str]:
    if isinstance(action, ScoreAction):
        return (0, (), action.category.value)
    if isinstance(action, RerollAction):
        return (1, action.indices, "")
    return (2, (), "")


def reroll_indices_for_keepers(hand: Dice, keepers: Dice) -> tuple[int, ...]:
    kept_indices: set[int] = set()
    start = 0
    for value in keepers:
        for index in range(start, len(hand)):
            if index not in kept_indices and hand[index] == value:
                kept_indices.add(index)
                start = index + 1
                break
        else:
            raise ValueError("Kept dice must be a submultiset of the hand")
    return tuple(index for index in range(len(hand)) if index not in kept_indices)


class TurnPlanner:
    def __init__(self, game: YatzyGame, player_id: int, horizon: int = 3) -> None:
        if game.phase is not Phase.AWAITING_ACTION or game.hand is None:
            raise ValueError("Turn planning requires a rolled hand")
        if game.current_player.player_id != player_id:
            raise ValueError("A controller can only plan its own turn")
        self.game = game
        self.player_id = player_id
        self.variant = game.variant
        self.space = dice_space(self.variant.dice_count)
        self.evaluator = PositionEvaluator(game, player_id)
        self.available_rerolls = game.remaining_base_rerolls + (
            game.current_player.saved_rerolls if self.variant.maxi else 0
        )
        self.depth = min(self.available_rerolls, max(0, horizon))
        self._score_cache: dict[tuple[int, Dice], float] = {}
        self._option_cache: dict[Dice, tuple[ScoreOption, ...]] = {}
        self._keepers: dict[Dice, float] = {}
        self._built = False

    def _resources(self, rerolls_taken: int) -> tuple[int, int]:
        base = self.game.remaining_base_rerolls
        saved = self.game.current_player.saved_rerolls
        for _ in range(rerolls_taken):
            if base:
                base -= 1
            elif self.variant.maxi and saved:
                saved -= 1
            else:
                raise ValueError("Reroll horizon exceeds available resources")
        return base, saved

    def _options(self, hand: Dice) -> tuple[ScoreOption, ...]:
        cached = self._option_cache.get(hand)
        if cached is None:
            cached = tuple(self.game.current_player.scorecard.score_options(hand))
            self._option_cache[hand] = cached
        return cached

    def _best_score(self, hand: Dice, rerolls_taken: int) -> float:
        key = (rerolls_taken, hand)
        cached = self._score_cache.get(key)
        if cached is not None:
            return cached
        base, saved = self._resources(rerolls_taken)
        value = max(
            self.evaluator.score_equity(option, base, saved)
            for option in self._options(hand)
        )
        self._score_cache[key] = value
        return value

    def _build(self) -> None:
        if self._built:
            return
        if self.depth == 0:
            self._built = True
            return
        rolls: list[dict[Dice, float]] = [
            {} for _ in range(self.depth + 1)
        ]
        base, saved = self._resources(self.depth)
        rolls[self.depth] = {
            hand: max(
                self.evaluator.score_equity(option, base, saved)
                for option in self._options(hand)
            )
            for hand in self.space.hands
        }
        keeper_layers: list[dict[Dice, float]] = [
            {} for _ in range(self.depth + 1)
        ]
        for taken in range(self.depth - 1, -1, -1):
            following = rolls[taken + 1]
            keepers: dict[Dice, float] = {}
            for keeper in reversed(self.space.keepers):
                if len(keeper) == self.variant.dice_count:
                    keepers[keeper] = following[keeper]
                else:
                    keepers[keeper] = sum(
                        keepers[add_die(keeper, value)] for value in range(1, 7)
                    ) / 6
            keeper_layers[taken] = keepers
            current: dict[Dice, float] = {}
            for hand in self.space.hands:
                score = self._best_score(hand, taken)
                reroll = max(keepers[item] for item in self.space.proper_keepers[hand])
                current[hand] = max(score, reroll)
            rolls[taken] = current
        self._keepers = keeper_layers[0]
        self._built = True

    def rank_actions(self) -> list[RankedAction]:
        hand = self.game.hand
        assert hand is not None
        base, saved = self._resources(0)
        ranked = [
            RankedAction(
                ScoreAction(option.category),
                self.evaluator.score_equity(option, base, saved),
            )
            for option in self._options(hand)
        ]
        if self.depth:
            self._build()
            ranked.extend(
                RankedAction(
                    RerollAction(reroll_indices_for_keepers(hand, keepers)),
                    self._keepers[keepers],
                )
                for keepers in self.space.proper_keepers[hand]
            )
        return sorted(
            ranked,
            key=lambda item: (-item.equity, _action_key(item.action)),
        )


class HeuristicController:
    NOISE = {
        Difficulty.VERY_EASY: 1.0,
        Difficulty.EASY: 0.55,
        Difficulty.MEDIUM: 0.25,
        Difficulty.HARD: 0.0,
        Difficulty.VERY_HARD: 0.0,
    }

    def __init__(
        self,
        difficulty: Difficulty = Difficulty.HARD,
        *,
        rng: random.Random | None = None,
    ) -> None:
        self.difficulty = Difficulty(difficulty)
        self._rng = rng or random.Random()

    def rank_actions(self, game: YatzyGame, player_id: int) -> list[RankedAction]:
        if game.current_player.player_id != player_id:
            raise ValueError("A controller can only choose for the current player")
        if game.phase is Phase.AWAITING_ROLL:
            return [RankedAction(RollAction(), 0.0)]
        if game.phase is not Phase.AWAITING_ACTION:
            return []
        horizon = 4 if self.difficulty is Difficulty.VERY_HARD else 3
        return TurnPlanner(game, player_id, horizon).rank_actions()

    def choose_action(self, game: YatzyGame, player_id: int) -> Action:
        ranked = self.rank_actions(game, player_id)
        if not ranked:
            raise ValueError("No legal actions are available")
        noise = self.NOISE[self.difficulty]
        if not noise:
            return ranked[0].action
        lowest = min(item.equity for item in ranked)
        spread = max(item.equity for item in ranked) - lowest
        if spread <= 1e-12:
            return self._rng.choice(ranked).action
        return max(
            ranked,
            key=lambda item: (item.equity - lowest) / spread
            + self._rng.gauss(0, noise),
        ).action
