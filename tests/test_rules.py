from __future__ import annotations

import pytest
from libyatzy import Category, Scorecard, Variant, categories_for, score_category
from libyatzy.rules import max_category_score


@pytest.mark.parametrize(
    ("category", "dice", "expected"),
    [
        (Category.ONES, [1, 1, 2, 3, 1], 3),
        (Category.SIXES, [6, 6, 2, 3, 6], 18),
        (Category.PAIR, [6, 6, 5, 5, 4], 12),
        (Category.TWO_PAIRS, [6, 6, 5, 5, 4], 22),
        (Category.THREE_OF_A_KIND, [6, 6, 6, 5, 4], 18),
        (Category.FOUR_OF_A_KIND, [6, 6, 6, 6, 4], 24),
        (Category.FULL_HOUSE, [5, 5, 6, 6, 6], 28),
        (Category.FULL_HOUSE, [6, 6, 6, 6, 6], 0),
        (Category.SMALL_STRAIGHT, [1, 2, 3, 4, 5], 15),
        (Category.SMALL_STRAIGHT, [2, 3, 4, 5, 6], 0),
        (Category.LARGE_STRAIGHT, [2, 3, 4, 5, 6], 20),
        (Category.CHANCE, [2, 3, 4, 5, 6], 20),
        (Category.YATZY, [4, 4, 4, 4, 4], 50),
        (Category.YATZY, [4, 4, 4, 4, 5], 0),
    ],
)
def test_yatzy_scoring(category: Category, dice: list[int], expected: int) -> None:
    assert score_category(category, dice, Variant.YATZY) == expected


@pytest.mark.parametrize(
    ("category", "dice", "expected"),
    [
        (Category.THREE_OF_A_KIND, [6, 6, 6, 5, 4], 27),
        (Category.FOUR_OF_A_KIND, [6, 6, 6, 6, 4], 28),
        (Category.FULL_HOUSE, [6, 6, 5, 5, 5], 25),
        (Category.SMALL_STRAIGHT, [1, 2, 3, 4, 6], 30),
        (Category.SMALL_STRAIGHT, [1, 2, 3, 5, 6], 0),
        (Category.LARGE_STRAIGHT, [1, 2, 3, 4, 5], 40),
        (Category.YATZY, [4, 4, 4, 4, 4], 50),
    ],
)
def test_yahtzee_scoring(category: Category, dice: list[int], expected: int) -> None:
    assert score_category(category, dice, Variant.YAHTZEE) == expected


@pytest.mark.parametrize(
    ("category", "dice", "expected"),
    [
        (Category.THREE_PAIRS, [4, 4, 5, 5, 6, 6], 30),
        (Category.FIVE_OF_A_KIND, [6, 6, 6, 6, 6, 1], 30),
        (Category.FULL_HOUSE, [6, 6, 6, 5, 5, 1], 28),
        (Category.CASTLE, [6, 6, 6, 5, 5, 5], 33),
        (Category.TOWER, [4, 4, 4, 4, 2, 2], 20),
        (Category.SMALL_STRAIGHT, [1, 2, 3, 4, 5, 6], 15),
        (Category.LARGE_STRAIGHT, [1, 2, 3, 4, 5, 6], 20),
        (Category.FULL_STRAIGHT, [1, 2, 3, 4, 5, 6], 21),
        (Category.YATZY, [4, 4, 4, 4, 4, 4], 100),
    ],
)
def test_maxi_scoring(category: Category, dice: list[int], expected: int) -> None:
    assert score_category(category, dice, Variant.MAXI_YATZY) == expected


def test_every_variant_has_unique_categories_and_consistent_maxima() -> None:
    for variant in Variant:
        categories = categories_for(variant)
        assert len(categories) == variant.round_count
        assert len(categories) == len(set(categories))
        dice = [1] * variant.dice_count
        for category in categories:
            score = score_category(category, dice, variant)
            assert 0 <= score <= max_category_score(category, variant)


def test_upper_bonus_and_progress_are_derived_from_scores() -> None:
    scorecard = Scorecard(Variant.YATZY)
    dice = [6, 6, 6, 1, 2]
    assert scorecard.commit(dice, Category.SIXES).total == 18
    assert scorecard.upper_bonus_remaining == 45
    assert not scorecard.upper_bonus_lost
    for category, value in zip(
        (Category.ONES, Category.TWOS, Category.THREES, Category.FOURS, Category.FIVES),
        (1, 2, 3, 4, 5),
    ):
        scorecard.commit([value, value, value, 6, 6], category)
    assert scorecard.upper_total == 63
    assert scorecard.upper_bonus == 50
    assert scorecard.total == 113


def test_forced_yatzy_only_offers_next_category() -> None:
    scorecard = Scorecard(Variant.FORCED_YATZY)
    options = scorecard.score_options([6, 6, 6, 6, 6])
    assert [option.category for option in options] == [Category.ONES]
    scorecard.zero_unfilled()
    assert scorecard.filled
    assert scorecard.score_options([6] * 5) == []


def test_forced_and_maxi_bonus_thresholds() -> None:
    assert Scorecard(Variant.FORCED_YATZY).upper_bonus_target == 42
    assert Scorecard(Variant.MAXI_YATZY).upper_bonus_target == 84
    assert Scorecard(Variant.FORCED_MAXI_YATZY).upper_bonus_target == 63
    assert Scorecard(Variant.YAHTZEE).upper_bonus == 0


def test_yahtzee_bonus_requires_matching_upper_category_first() -> None:
    scorecard = Scorecard(Variant.YAHTZEE)
    scorecard.commit([1] * 5, Category.YATZY)
    options = scorecard.score_options([1] * 5)
    assert [option.category for option in options] == [Category.ONES]
    result = scorecard.commit([1] * 5, Category.ONES)
    assert (result.score, result.yahtzee_bonus, result.total) == (5, 100, 105)
    options = scorecard.score_options([1] * 5)
    assert Category.FULL_HOUSE in {option.category for option in options}
    full_house = next(option for option in options if option.category == Category.FULL_HOUSE)
    assert (full_house.score, full_house.yahtzee_bonus) == (25, 100)


def test_yahtzee_joker_falls_back_to_zero_upper_categories() -> None:
    scorecard = Scorecard(Variant.YAHTZEE)
    scorecard.commit([1] * 5, Category.YATZY)
    scorecard.commit([1] * 5, Category.ONES)
    for category in categories_for(Variant.YAHTZEE)[6:]:
        if category != Category.YATZY and scorecard.scores[category] is None:
            scorecard.scores[category] = 0
    options = scorecard.score_options([1] * 5)
    assert options
    assert all(option.category in categories_for(Variant.YAHTZEE)[:6] for option in options)
    result = scorecard.commit([1] * 5, Category.TWOS)
    assert (result.score, result.yahtzee_bonus) == (0, 100)


def test_zero_yahtzee_does_not_enable_bonus_or_joker() -> None:
    scorecard = Scorecard(Variant.YAHTZEE)
    scorecard.commit([1, 2, 3, 4, 5], Category.YATZY)
    options = scorecard.score_options([6] * 5)
    assert len(options) == 12
    assert all(option.yahtzee_bonus == 0 for option in options)
