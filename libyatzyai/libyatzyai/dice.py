from __future__ import annotations

from bisect import insort
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, combinations_with_replacement
from math import factorial

from libyatzy import Category, Variant, score_category


Dice = tuple[int, ...]
Moments = tuple[float, float]


@dataclass(frozen=True, slots=True)
class CategoryStatistics:
    mean: float
    variance: float


@dataclass(frozen=True, slots=True)
class DiceSpace:
    dice_count: int
    hands: tuple[Dice, ...]
    keepers: tuple[Dice, ...]
    proper_keepers: dict[Dice, tuple[Dice, ...]]
    weights: dict[Dice, float]


def add_die(dice: Dice, value: int) -> Dice:
    result = list(dice)
    insort(result, value)
    return tuple(result)


def remove_die(dice: Dice, value: int) -> Dice:
    result = list(dice)
    result.remove(value)
    return tuple(result)


@lru_cache(maxsize=2)
def dice_space(dice_count: int) -> DiceSpace:
    hands = tuple(combinations_with_replacement(range(1, 7), dice_count))
    keepers = tuple(
        keeper
        for size in range(dice_count + 1)
        for keeper in combinations_with_replacement(range(1, 7), size)
    )
    proper: dict[Dice, tuple[Dice, ...]] = {}
    for hand in hands:
        subsets: set[Dice] = set()
        for size in range(dice_count):
            for indices in combinations(range(dice_count), size):
                subsets.add(tuple(hand[index] for index in indices))
        proper[hand] = tuple(sorted(subsets, key=lambda item: (len(item), item)))
    denominator = 6**dice_count
    weights: dict[Dice, float] = {}
    for hand in hands:
        permutations = factorial(dice_count)
        for count in Counter(hand).values():
            permutations //= factorial(count)
        weights[hand] = permutations / denominator
    return DiceSpace(dice_count, hands, keepers, proper, weights)


def keeper_moments(space: DiceSpace, following: dict[Dice, Moments]) -> dict[Dice, Moments]:
    result: dict[Dice, Moments] = {}
    for keeper in reversed(space.keepers):
        if len(keeper) == space.dice_count:
            result[keeper] = following[keeper]
            continue
        outcomes = [result[add_die(keeper, value)] for value in range(1, 7)]
        result[keeper] = (
            sum(moment[0] for moment in outcomes) / 6,
            sum(moment[1] for moment in outcomes) / 6,
        )
    return result


@lru_cache(maxsize=None)
def category_statistics(
    variant: Variant, category: Category, rerolls: int = 2
) -> CategoryStatistics:
    if rerolls < 0:
        raise ValueError("Reroll count must be non-negative")
    space = dice_space(variant.dice_count)
    roll: dict[Dice, Moments] = {}
    for hand in space.hands:
        score = score_category(category, hand, variant)
        roll[hand] = (float(score), float(score * score))
    for _ in range(rerolls):
        keepers = keeper_moments(space, roll)
        roll = {}
        for hand in space.hands:
            score = score_category(category, hand, variant)
            best = (float(score), float(score * score))
            for keeper in space.proper_keepers[hand]:
                candidate = keepers[keeper]
                if candidate[0] > best[0] + 1e-12 or (
                    abs(candidate[0] - best[0]) <= 1e-12
                    and candidate[1] < best[1]
                ):
                    best = candidate
            roll[hand] = best
    mean = sum(space.weights[hand] * roll[hand][0] for hand in space.hands)
    second = sum(space.weights[hand] * roll[hand][1] for hand in space.hands)
    return CategoryStatistics(mean, max(0.0, second - mean * mean))
