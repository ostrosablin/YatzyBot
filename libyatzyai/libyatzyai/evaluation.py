from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import erf, sqrt

from libyatzy import Category, Player, ScoreOption, Variant, YatzyGame
from libyatzy.rules import UPPER_CATEGORIES, max_category_score, upper_bonus_value

from .dice import category_statistics


_MAXI_FUTURE_REROLLS = 5


@dataclass(frozen=True, slots=True)
class Projection:
    mean: float
    variance: float


@lru_cache(maxsize=8192)
def _open_category_projection(
    variant: Variant, categories: tuple[Category, ...]
) -> Projection:
    statistics = [
        category_statistics(
            variant,
            category,
            _MAXI_FUTURE_REROLLS
            if variant is Variant.MAXI_YATZY and category not in UPPER_CATEGORIES
            else 2,
        )
        for category in categories
    ]
    return Projection(
        sum(item.mean for item in statistics),
        sum(item.variance for item in statistics),
    )


@lru_cache(maxsize=8192)
def _open_category_maximum(
    variant: Variant, categories: tuple[Category, ...]
) -> int:
    return sum(max_category_score(category, variant) for category in categories)


def _normal_probability(difference: float, variance: float) -> float:
    return 0.5 * (1 + erf(difference / sqrt(2 * max(1.0, variance))))


@lru_cache(maxsize=1024)
def _reroll_bank_projection(saved: int, future_turns: int) -> Projection:
    if saved <= 0 or future_turns <= 0:
        return Projection(0.0, 0.0)
    useful = min(saved, future_turns * 8)
    value = sum(max(2.0, 7.0 - 0.35 * index) for index in range(useful))
    return Projection(value, value * 5.0)


@lru_cache(maxsize=8192)
def _maxi_correlation_adjustment(
    variant: Variant,
    categories: tuple[Category, ...],
    saved_rerolls: int,
    future_turns: int,
) -> Projection:
    if not variant.maxi or future_turns <= 1:
        return Projection(0.0, 0.0)
    related = tuple(
        category
        for category in categories
        if category in (Category.FIVE_OF_A_KIND, Category.CASTLE, Category.TOWER)
    )
    if len(related) < 2:
        return Projection(0.0, 0.0)
    difficulty = sum(
        1
        - category_statistics(variant, category).mean
        / max_category_score(category, variant)
        for category in related
    )
    group_mean = sum(
        category_statistics(variant, category).mean for category in related
    )
    budget_relief = 1 + saved_rerolls / 3 + max(0, future_turns - 2) / 10
    penalty = min(group_mean * 0.3, difficulty * 4.0 / budget_relief)
    return Projection(-penalty, penalty * 8.0)


class PositionEvaluator:
    def __init__(self, game: YatzyGame, player_id: int) -> None:
        self.variant = game.variant
        self.player = game.player_map[player_id]
        self.scorecard = self.player.scorecard
        self.open_categories = tuple(
            category for category, score in self.scorecard.scores.items() if score is None
        )
        self.current_total = self.scorecard.total
        self.current_upper_total = self.scorecard.upper_total
        self.current_yahtzee_score = self.scorecard.scores.get(Category.YATZY)
        self.bonus_target = self.scorecard.upper_bonus_target
        self.bonus_value = upper_bonus_value(self.variant)
        self.opponents = tuple(
            self._project_player(player)
            for player in game.players
            if player.player_id != player_id
        )
        self.has_opponents = bool(self.opponents)

    def _project_player(self, player: Player) -> Projection:
        categories = tuple(
            category for category, score in player.scorecard.scores.items() if score is None
        )
        return self._projection(
            categories=categories,
            total=player.scorecard.total,
            upper_total=player.scorecard.upper_total,
            saved_rerolls=player.saved_rerolls,
            yahtzee_score=player.scorecard.scores.get(Category.YATZY),
        )

    def _projection(
        self,
        *,
        categories: tuple[Category, ...],
        total: int,
        upper_total: int,
        saved_rerolls: int,
        yahtzee_score: int | None,
    ) -> Projection:
        future = _open_category_projection(self.variant, categories)
        future_turns = len(categories)
        bank = (
            _reroll_bank_projection(saved_rerolls, future_turns)
            if self.variant.maxi
            else Projection(0.0, 0.0)
        )
        correlation = _maxi_correlation_adjustment(
            self.variant, categories, saved_rerolls, future_turns
        )
        bonus_value = self.bonus_value
        bonus_already = bonus_value if upper_total >= self.bonus_target else 0
        upper_open = tuple(category for category in categories if category in UPPER_CATEGORIES)
        upper_future = _open_category_projection(self.variant, upper_open)
        upper_dice_target = self.bonus_target // 21
        upper_target = sum(
            max_category_score(category, self.variant)
            // self.variant.dice_count
            * upper_dice_target
            for category in upper_open
        )
        upper_expectation = (
            upper_future.mean
            if self.variant.forced or self.variant.yahtzee
            else upper_target
        )
        achievable = upper_total + _open_category_maximum(self.variant, upper_open)
        if bonus_already:
            bonus_probability = 1.0
        elif achievable < self.bonus_target:
            bonus_probability = 0.0
        else:
            bonus_probability = _normal_probability(
                upper_total
                + upper_expectation
                - self.bonus_target
                + 0.5,
                upper_future.variance,
            )
        expected_bonus = bonus_probability * bonus_value - bonus_already
        bonus_variance = bonus_probability * (1 - bonus_probability) * bonus_value**2
        extra_yahtzee_mean = 0.0
        extra_yahtzee_variance = 0.0
        if self.variant.yahtzee and yahtzee_score == 50 and future_turns:
            probability = min(0.035, 0.75 / future_turns)
            extra_yahtzee_mean = future_turns * probability * 100
            extra_yahtzee_variance = (
                future_turns * probability * (1 - probability) * 10000
            )
        return Projection(
            total
            + future.mean
            + bank.mean
            + correlation.mean
            + expected_bonus
            + extra_yahtzee_mean,
            max(
                0.0,
                future.variance
                + bank.variance
                + correlation.variance
                + bonus_variance
                + extra_yahtzee_variance,
            ),
        )

    def after_score(
        self, option: ScoreOption, base_rerolls: int, saved_rerolls: int
    ) -> Projection:
        categories = tuple(
            category for category in self.open_categories if category is not option.category
        )
        upper_score = option.score if option.category in UPPER_CATEGORIES else 0
        yahtzee_score = self.current_yahtzee_score
        if option.category is Category.YATZY:
            yahtzee_score = option.score
        bank = saved_rerolls + base_rerolls if self.variant.maxi else saved_rerolls
        return self._projection(
            categories=categories,
            total=self.current_total + option.total,
            upper_total=self.current_upper_total + upper_score,
            saved_rerolls=bank,
            yahtzee_score=yahtzee_score,
        )

    def equity(self, own: Projection) -> float:
        if not self.has_opponents:
            return own.mean
        match_points = sum(
            _normal_probability(
                own.mean - opponent.mean, own.variance + opponent.variance
            )
            for opponent in self.opponents
        ) / len(self.opponents)
        if match_points >= 0.05:
            return match_points
        maximum = 700.0 if self.variant.maxi else 1600.0 if self.variant.yahtzee else 450.0
        fallback_weight = (0.05 - match_points) / 0.05
        return match_points + fallback_weight * 0.05 * min(1.0, own.mean / maximum)

    def score_equity(
        self, option: ScoreOption, base_rerolls: int, saved_rerolls: int
    ) -> float:
        return self.equity(self.after_score(option, base_rerolls, saved_rerolls))
