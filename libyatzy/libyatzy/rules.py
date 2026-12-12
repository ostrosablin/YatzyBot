from __future__ import annotations

from collections import Counter
from enum import StrEnum
from typing import Iterable, Sequence

from .models import Variant


class Category(StrEnum):
    ONES = "on"
    TWOS = "tw"
    THREES = "th"
    FOURS = "fo"
    FIVES = "fi"
    SIXES = "si"
    PAIR = "op"
    TWO_PAIRS = "tp"
    THREE_PAIRS = "3p"
    THREE_OF_A_KIND = "tk"
    FOUR_OF_A_KIND = "fk"
    FIVE_OF_A_KIND = "5k"
    FULL_HOUSE = "fh"
    CASTLE = "ca"
    TOWER = "to"
    SMALL_STRAIGHT = "ss"
    LARGE_STRAIGHT = "ls"
    FULL_STRAIGHT = "fs"
    CHANCE = "ch"
    YATZY = "ya"


UPPER_CATEGORIES = (
    Category.ONES,
    Category.TWOS,
    Category.THREES,
    Category.FOURS,
    Category.FIVES,
    Category.SIXES,
)

_YATZY_LOWER = (
    Category.PAIR,
    Category.TWO_PAIRS,
    Category.THREE_OF_A_KIND,
    Category.FOUR_OF_A_KIND,
    Category.FULL_HOUSE,
    Category.SMALL_STRAIGHT,
    Category.LARGE_STRAIGHT,
    Category.CHANCE,
    Category.YATZY,
)

_MAXI_LOWER = (
    Category.PAIR,
    Category.TWO_PAIRS,
    Category.THREE_PAIRS,
    Category.THREE_OF_A_KIND,
    Category.FOUR_OF_A_KIND,
    Category.FIVE_OF_A_KIND,
    Category.FULL_HOUSE,
    Category.CASTLE,
    Category.TOWER,
    Category.SMALL_STRAIGHT,
    Category.LARGE_STRAIGHT,
    Category.FULL_STRAIGHT,
    Category.CHANCE,
    Category.YATZY,
)

_YAHTZEE_LOWER = (
    Category.THREE_OF_A_KIND,
    Category.FOUR_OF_A_KIND,
    Category.FULL_HOUSE,
    Category.SMALL_STRAIGHT,
    Category.LARGE_STRAIGHT,
    Category.CHANCE,
    Category.YATZY,
)


def categories_for(variant: Variant) -> tuple[Category, ...]:
    lower = (
        _YAHTZEE_LOWER
        if variant.yahtzee
        else _MAXI_LOWER
        if variant.maxi
        else _YATZY_LOWER
    )
    return UPPER_CATEGORIES + lower


def lower_categories_for(variant: Variant) -> tuple[Category, ...]:
    return categories_for(variant)[len(UPPER_CATEGORIES) :]


def upper_bonus_threshold(variant: Variant) -> int:
    value = 84 if variant.maxi else 63
    return value - 21 if variant.forced else value


def upper_bonus_value(variant: Variant) -> int:
    if variant.yahtzee:
        return 35
    return 100 if variant.maxi else 50


def validate_dice(dice: Sequence[int], variant: Variant) -> tuple[int, ...]:
    values = tuple(dice)
    if len(values) != variant.dice_count or any(
        isinstance(value, bool) or not isinstance(value, int) or value not in range(1, 7)
        for value in values
    ):
        raise ValueError(f"Expected {variant.dice_count} dice with values from 1 to 6")
    return values


def _groups(dice: Sequence[int], sizes: Iterable[int]) -> int:
    counts = Counter(dice)
    total = 0
    for size in sorted(sizes, reverse=True):
        candidates = [value for value, count in counts.items() if count >= size]
        if not candidates:
            return 0
        value = max(candidates)
        total += value * size
        del counts[value]
    return total


def _of_a_kind(dice: Sequence[int], size: int, yahtzee: bool) -> int:
    counts = Counter(dice)
    candidates = [value for value, count in counts.items() if count >= size]
    if not candidates:
        return 0
    return sum(dice) if yahtzee else max(candidates) * size


def _yahtzee_straight(dice: Sequence[int], size: int) -> int:
    values = sorted(set(dice))
    run = 1
    for previous, current in zip(values, values[1:]):
        run = run + 1 if current == previous + 1 else 1
        if run >= size:
            return 30 if size == 4 else 40
    return 0


def _yatzy_straight(dice: Sequence[int], start: int, end: int) -> int:
    expected = set(range(start, end + 1))
    return sum(expected) if expected.issubset(dice) else 0


def score_category(
    category: Category,
    dice: Sequence[int],
    variant: Variant,
    *,
    joker: bool = False,
) -> int:
    values = validate_dice(dice, variant)
    if category not in categories_for(variant):
        raise ValueError(f"Category {category} is not available in {variant}")
    if category in UPPER_CATEGORIES:
        target = UPPER_CATEGORIES.index(category) + 1
        return sum(value for value in values if value == target)
    if joker:
        if category == Category.FULL_HOUSE:
            return 25
        if category == Category.SMALL_STRAIGHT:
            return 30
        if category == Category.LARGE_STRAIGHT:
            return 40
        if category in (
            Category.THREE_OF_A_KIND,
            Category.FOUR_OF_A_KIND,
            Category.CHANCE,
        ):
            return sum(values)
    if category == Category.PAIR:
        return _groups(values, (2,))
    if category == Category.TWO_PAIRS:
        return _groups(values, (2, 2))
    if category == Category.THREE_PAIRS:
        return _groups(values, (2, 2, 2))
    if category == Category.THREE_OF_A_KIND:
        return _of_a_kind(values, 3, variant.yahtzee)
    if category == Category.FOUR_OF_A_KIND:
        return _of_a_kind(values, 4, variant.yahtzee)
    if category == Category.FIVE_OF_A_KIND:
        return _of_a_kind(values, 5, False)
    if category == Category.FULL_HOUSE:
        score = _groups(values, (2, 3))
        return 25 if score and variant.yahtzee else score
    if category == Category.CASTLE:
        return _groups(values, (3, 3))
    if category == Category.TOWER:
        return _groups(values, (2, 4))
    if category == Category.SMALL_STRAIGHT:
        return (
            _yahtzee_straight(values, 4)
            if variant.yahtzee
            else _yatzy_straight(values, 1, 5)
        )
    if category == Category.LARGE_STRAIGHT:
        return (
            _yahtzee_straight(values, 5)
            if variant.yahtzee
            else _yatzy_straight(values, 2, 6)
        )
    if category == Category.FULL_STRAIGHT:
        return _yatzy_straight(values, 1, 6)
    if category == Category.CHANCE:
        return sum(values)
    if category == Category.YATZY:
        if len(set(values)) != 1:
            return 0
        return 100 if variant.maxi else 50
    raise ValueError(f"Unsupported category {category}")


def max_category_score(category: Category, variant: Variant) -> int:
    if category in UPPER_CATEGORIES:
        return (UPPER_CATEGORIES.index(category) + 1) * variant.dice_count
    fixed = {
        Category.PAIR: 12,
        Category.TWO_PAIRS: 22,
        Category.THREE_PAIRS: 30,
        Category.FIVE_OF_A_KIND: 30,
        Category.CASTLE: 33,
        Category.TOWER: 34,
        Category.SMALL_STRAIGHT: 30 if variant.yahtzee else 15,
        Category.LARGE_STRAIGHT: 40 if variant.yahtzee else 20,
        Category.FULL_STRAIGHT: 21,
        Category.YATZY: 100 if variant.maxi else 50,
    }
    if category in fixed:
        return fixed[category]
    if category in (
        Category.THREE_OF_A_KIND,
        Category.FOUR_OF_A_KIND,
        Category.FULL_HOUSE,
        Category.CHANCE,
    ):
        if category == Category.FULL_HOUSE:
            return 25 if variant.yahtzee else 28
        if not variant.yahtzee and category in (
            Category.THREE_OF_A_KIND,
            Category.FOUR_OF_A_KIND,
        ):
            return 18 if category == Category.THREE_OF_A_KIND else 24
        return 6 * variant.dice_count
    return 6 * variant.dice_count
