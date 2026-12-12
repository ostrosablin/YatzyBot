from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from .errors import ErrorCode, GameError
from .models import Variant
from .rules import (
    UPPER_CATEGORIES,
    Category,
    categories_for,
    lower_categories_for,
    score_category,
    upper_bonus_threshold,
    upper_bonus_value,
    validate_dice,
)


@dataclass(frozen=True, slots=True)
class ScoreOption:
    category: Category
    score: int
    upper_bonus: int = 0
    yahtzee_bonus: int = 0
    joker: bool = False

    @property
    def total(self) -> int:
        return self.score + self.upper_bonus + self.yahtzee_bonus


@dataclass(frozen=True, slots=True)
class ScoreResult:
    category: Category
    score: int
    upper_bonus: int = 0
    yahtzee_bonus: int = 0

    @property
    def total(self) -> int:
        return self.score + self.upper_bonus + self.yahtzee_bonus


class Scorecard:
    def __init__(self, variant: Variant) -> None:
        self.variant = variant
        self.scores: dict[Category, int | None] = {
            category: None for category in categories_for(variant)
        }
        self.yahtzee_bonus = 0

    @property
    def upper_total(self) -> int:
        return sum(self.scores[category] or 0 for category in UPPER_CATEGORIES)

    @property
    def upper_bonus(self) -> int:
        if self.upper_total >= upper_bonus_threshold(self.variant):
            return upper_bonus_value(self.variant)
        return 0

    @property
    def lower_total(self) -> int:
        return sum(
            score or 0
            for category, score in self.scores.items()
            if category not in UPPER_CATEGORIES
        ) + self.yahtzee_bonus

    @property
    def total(self) -> int:
        return self.upper_total + self.upper_bonus + self.lower_total

    @property
    def filled(self) -> bool:
        return all(score is not None for score in self.scores.values())

    @property
    def filled_count(self) -> int:
        return sum(score is not None for score in self.scores.values())

    @property
    def upper_bonus_target(self) -> int:
        return upper_bonus_threshold(self.variant)

    @property
    def upper_bonus_remaining(self) -> int:
        return max(0, self.upper_bonus_target - self.upper_total)

    @property
    def upper_bonus_lost(self) -> bool:
        if self.upper_bonus:
            return False
        achievable = self.upper_total + sum(
            (index + 1) * self.variant.dice_count
            for index, category in enumerate(UPPER_CATEGORIES)
            if self.scores[category] is None
        )
        return achievable < self.upper_bonus_target

    @property
    def expected_upper_delta(self) -> int:
        expected_dice = self.upper_bonus_target // 21
        return sum(
            (self.scores[category] or 0) - (index + 1) * expected_dice
            for index, category in enumerate(UPPER_CATEGORIES)
            if self.scores[category] is not None
        )

    def zero_unfilled(self) -> None:
        for category in self.scores:
            if self.scores[category] is None:
                self.scores[category] = 0

    def _option(
        self,
        category: Category,
        dice: Sequence[int],
        *,
        joker: bool = False,
        yahtzee_bonus: int = 0,
    ) -> ScoreOption:
        score = score_category(category, dice, self.variant, joker=joker)
        upper_bonus = 0
        if category in UPPER_CATEGORIES:
            before = self.upper_total
            after = before + score
            threshold = self.upper_bonus_target
            if before < threshold <= after:
                upper_bonus = upper_bonus_value(self.variant)
        return ScoreOption(category, score, upper_bonus, yahtzee_bonus, joker)

    def _yahtzee_joker_options(self, dice: Sequence[int]) -> list[ScoreOption] | None:
        if not self.variant.yahtzee or not self.scores[Category.YATZY]:
            return None
        if len(set(dice)) != 1:
            return None
        matching_upper = UPPER_CATEGORIES[dice[0] - 1]
        if self.scores[matching_upper] is None:
            return [self._option(matching_upper, dice, yahtzee_bonus=100)]
        lower = [
            self._option(category, dice, joker=True, yahtzee_bonus=100)
            for category in lower_categories_for(self.variant)
            if self.scores[category] is None
        ]
        if lower:
            return lower
        return [
            self._option(category, dice, joker=True, yahtzee_bonus=100)
            for category in UPPER_CATEGORIES
            if self.scores[category] is None
        ]

    def score_options(self, dice: Sequence[int]) -> list[ScoreOption]:
        values = validate_dice(dice, self.variant)
        joker_options = self._yahtzee_joker_options(values)
        if joker_options is not None:
            options = joker_options
        else:
            options = [
                self._option(category, values)
                for category in categories_for(self.variant)
                if self.scores[category] is None
            ]
            if self.variant.forced:
                options = options[:1]
        order = {category: index for index, category in enumerate(categories_for(self.variant))}
        return sorted(options, key=lambda option: (-option.total, order[option.category]))

    def commit(self, dice: Sequence[int], category: Category) -> ScoreResult:
        option = next(
            (option for option in self.score_options(dice) if option.category == category),
            None,
        )
        if option is None:
            raise GameError(
                ErrorCode.CATEGORY_UNAVAILABLE,
                category=category.value,
            )
        self.scores[category] = option.score
        self.yahtzee_bonus += option.yahtzee_bonus
        return ScoreResult(
            option.category,
            option.score,
            option.upper_bonus,
            option.yahtzee_bonus,
        )

    def serialize(self) -> dict[str, Any]:
        return {
            "scores": {
                category.value: score for category, score in self.scores.items()
            },
            "yahtzee_bonus": self.yahtzee_bonus,
        }

    @classmethod
    def deserialize(cls, variant: Variant, data: dict[str, Any]) -> Scorecard:
        scorecard = cls(variant)
        serialized = data["scores"]
        if set(serialized) != {category.value for category in scorecard.scores}:
            raise ValueError("Scorecard categories do not match the game variant")
        for category in scorecard.scores:
            score = serialized[category.value]
            if score is not None and (
                isinstance(score, bool) or not isinstance(score, int) or score < 0
            ):
                raise ValueError("Scores must be non-negative integers or null")
            scorecard.scores[category] = score
        bonus = data.get("yahtzee_bonus", 0)
        if isinstance(bonus, bool) or not isinstance(bonus, int) or bonus < 0:
            raise ValueError("Invalid Yahtzee bonus")
        scorecard.yahtzee_bonus = bonus
        return scorecard
