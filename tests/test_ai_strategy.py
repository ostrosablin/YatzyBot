from __future__ import annotations

import random

import pytest
from libyatzy import Category, Phase, Variant, YatzyGame
from libyatzy.rules import categories_for
from libyatzyai import (
    Difficulty,
    HeuristicController,
    RandomController,
    RerollAction,
    ScoreAction,
    apply_action,
    category_statistics,
    dice_space,
    legal_actions,
)

from conftest import SequenceRandom


def started_game(variant: Variant, dice: list[int]) -> YatzyGame:
    game = YatzyGame(1, variant, random_source=SequenceRandom((6, 1)))
    game.join(2)
    game.start(1)
    assert game.current_player.player_id == 1
    game.roll(1, dice)
    return game


def test_dice_weights_and_yahtzee_probability_are_exact() -> None:
    for count in (5, 6):
        assert sum(dice_space(count).weights.values()) == pytest.approx(1.0)
    yahtzee = category_statistics(Variant.YAHTZEE, Category.YATZY)
    assert yahtzee.mean / 50 == pytest.approx(0.046028642525699)
    assert yahtzee.variance > 100


def test_category_statistics_account_for_additional_rerolls() -> None:
    regular = category_statistics(Variant.MAXI_YATZY, Category.SIXES)
    with_bank = category_statistics(Variant.MAXI_YATZY, Category.SIXES, 5)
    assert with_bank.mean > regular.mean
    assert with_bank.variance > 0
    with pytest.raises(ValueError, match="non-negative"):
        category_statistics(Variant.MAXI_YATZY, Category.SIXES, -1)


@pytest.mark.parametrize("variant", list(Variant))
def test_hard_is_deterministic_stateless_and_legal(variant: Variant) -> None:
    game = started_game(variant, [1, 2, 3, 4, 5, 6][: variant.dice_count])
    before = game.to_json()
    controller = HeuristicController(Difficulty.HARD)
    first = controller.choose_action(game, 1)
    second = HeuristicController(Difficulty.HARD).choose_action(game, 1)
    assert first == second
    assert first in legal_actions(game)
    assert game.to_json() == before


def test_reroll_targets_change_with_the_open_scorecard() -> None:
    open_straight = started_game(Variant.YATZY, [2, 2, 3, 4, 5])
    used_straight = started_game(Variant.YATZY, [2, 2, 3, 4, 5])
    used_straight.current_player.scorecard.scores[Category.LARGE_STRAIGHT] = 20
    first = HeuristicController().choose_action(open_straight, 1)
    second = HeuristicController().choose_action(used_straight, 1)
    assert first == RerollAction((1,))
    assert second == RerollAction((0, 1, 2, 3))


def test_maxi_five_sixes_preserves_upper_bonus_opportunity() -> None:
    game = started_game(Variant.MAXI_YATZY, [1, 6, 6, 6, 6, 6])
    game.rerolls_used = YatzyGame.BASE_REROLLS
    assert HeuristicController(Difficulty.HARD).choose_action(game, 1) == ScoreAction(
        Category.SIXES
    )


def test_forced_maxi_banks_rerolls_instead_of_chasing_ones() -> None:
    game = started_game(Variant.FORCED_MAXI_YATZY, [2, 3, 4, 5, 6, 6])
    assert HeuristicController().choose_action(game, 1) == ScoreAction(Category.ONES)


def test_forced_maxi_trades_low_yield_five_of_a_kind_for_rerolls() -> None:
    game = started_game(Variant.FORCED_MAXI_YATZY, [1, 2, 3, 4, 5, 6])
    for category in categories_for(game.variant):
        if category is Category.FIVE_OF_A_KIND:
            break
        game.current_player.scorecard.scores[category] = 0
    assert HeuristicController().choose_action(game, 1) == ScoreAction(
        Category.FIVE_OF_A_KIND
    )
    apply_action(game, ScoreAction(Category.FIVE_OF_A_KIND))
    assert game.players[0].saved_rerolls == 2


def test_repeat_yahtzee_uses_joker_and_takes_guaranteed_bonus() -> None:
    game = started_game(Variant.YAHTZEE, [6] * 5)
    game.current_player.scorecard.scores[Category.YATZY] = 50
    game.current_player.scorecard.scores[Category.SIXES] = 30
    action = HeuristicController().choose_action(game, 1)
    assert action == ScoreAction(Category.LARGE_STRAIGHT)
    option = next(
        option
        for option in game.score_options(1)
        if option.category is Category.LARGE_STRAIGHT
    )
    assert option.joker
    assert option.total == 140


def test_all_five_difficulty_slots_exist_and_hard_has_no_noise() -> None:
    assert list(Difficulty) == [
        Difficulty.VERY_EASY,
        Difficulty.EASY,
        Difficulty.MEDIUM,
        Difficulty.HARD,
        Difficulty.VERY_HARD,
    ]
    assert HeuristicController.NOISE[Difficulty.HARD] == 0
    assert HeuristicController.NOISE[Difficulty.VERY_HARD] == 0
    assert HeuristicController.NOISE[Difficulty.MEDIUM] == pytest.approx(0.25)
    assert HeuristicController.NOISE[Difficulty.EASY] == pytest.approx(0.55)
    assert (
        HeuristicController.NOISE[Difficulty.EASY]
        > HeuristicController.NOISE[Difficulty.MEDIUM]
        > 0
    )


def test_noisy_levels_choose_legal_actions_and_easy_visibly_varies() -> None:
    game = started_game(Variant.YATZY, [2, 2, 3, 4, 5])
    easy_actions = {
        HeuristicController(Difficulty.EASY, rng=random.Random(seed)).choose_action(
            game, 1
        )
        for seed in range(8)
    }
    assert len(easy_actions) > 1
    assert easy_actions <= set(legal_actions(game))
    for seed in range(4):
        action = HeuristicController(
            Difficulty.MEDIUM, rng=random.Random(seed)
        ).choose_action(game, 1)
        assert action in legal_actions(game)


@pytest.mark.parametrize("variant", list(Variant))
def test_hard_beats_uniform_dummy_on_deterministic_games(variant: Variant) -> None:
    wins = 0
    for seed in range(3):
        game = YatzyGame(
            1, variant, random_source=random.Random(1000 + seed)
        )
        game.join(2)
        game.start(1)
        hard = HeuristicController(Difficulty.HARD)
        dummy = RandomController(rng=random.Random(2000 + seed))
        while game.phase is not Phase.FINISHED:
            player_id = game.current_player.player_id
            controller = hard if player_id == 1 else dummy
            action = controller.choose_action(game, player_id)
            assert action in legal_actions(game)
            apply_action(game, action)
        wins += game.player_map[1].scorecard.total > game.player_map[2].scorecard.total
    assert wins == 3
