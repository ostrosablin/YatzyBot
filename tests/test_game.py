from __future__ import annotations

import json

import pytest
from libyatzy import (
    Category,
    ErrorCode,
    EventKind,
    GameError,
    Phase,
    PlayerKind,
    Variant,
    YatzyGame,
)

from conftest import SequenceRandom


def solo(variant: Variant = Variant.YATZY, **kwargs: object) -> YatzyGame:
    game = YatzyGame(1, variant, **kwargs)
    game.drain_events()
    game.start(1)
    game.drain_events()
    return game


def test_lobby_join_start_and_validation(random_source: SequenceRandom) -> None:
    random_source.values = iter([1, 2])
    game = YatzyGame(1, random_source=random_source)
    game.join(2, PlayerKind.BOT)
    with pytest.raises(GameError) as error:
        game.join(2)
    assert error.value.code is ErrorCode.ALREADY_IN_GAME
    with pytest.raises(GameError) as error:
        game.start(2)
    assert error.value.code is ErrorCode.OWNER_ONLY
    game.start(1)
    assert game.phase is Phase.AWAITING_ROLL
    assert game.player_map[2].kind is PlayerKind.BOT
    with pytest.raises(GameError):
        game.join(3)
    with pytest.raises(GameError) as error:
        game.roll(1)
    assert error.value.code in (ErrorCode.NOT_YOUR_TURN, ErrorCode.WRONG_STATE)


def test_turn_order_rerolls_ties() -> None:
    random_source = SequenceRandom([2, 6, 6, 4, 4, 5, 6, 1, 2])
    game = YatzyGame(1, random_source=random_source)
    game.join(2)
    game.join(3)
    game.drain_events()
    game.start(1)
    assert [player.player_id for player in game.players] == [3, 2, 1]
    started = next(event for event in game.drain_events() if event.kind.value == "game_started")
    assert started.data["turn_order"] == [3, 2, 1]
    assert len(started.data["order_rolls"]) == 9


def test_sorted_roll_toggle_and_reroll() -> None:
    random_source = SequenceRandom([5, 2])
    game = solo(random_source=random_source)
    assert game.roll(1, [3, 1, 2, 1, 6]) == (1, 1, 2, 3, 6)
    assert game.toggle_die(1, 1)
    assert game.toggle_die(1, 4)
    assert game.reroll_selection == {1, 4}
    assert game.reroll(1) == (1, 2, 2, 3, 5)
    assert game.reroll_selection == set()
    assert game.rerolls_used == 1
    game.select_all(1)
    assert game.reroll_selection == set(range(5))
    game.clear_selection(1)
    with pytest.raises(GameError) as error:
        game.reroll(1)
    assert error.value.code is ErrorCode.NO_SELECTION


def test_scored_event_contains_complete_dice_history_and_updated_scorecard() -> None:
    game = solo(random_source=SequenceRandom([6, 5]))
    game.roll(1, [1, 2, 3, 4, 5])
    game.drain_events()
    game.reroll(1, [4])
    game.drain_events()
    game.reroll(1, [4])
    game.drain_events()
    game.score(1, Category.SMALL_STRAIGHT)

    scored = next(
        event for event in game.drain_events() if event.kind is EventKind.TURN_SCORED
    )
    assert scored.data["dice_history"] == [
        [1, 2, 3, 4, 5],
        [1, 2, 3, 4, 6],
        [1, 2, 3, 4, 5],
    ]
    assert scored.data["scorecard"]["scores"][Category.SMALL_STRAIGHT.value] == 15
    assert game.dice_history == []


def test_version_one_save_restores_current_hand_as_dice_history() -> None:
    game = solo()
    game.roll(1, [1, 2, 3, 4, 5])
    data = game.serialize()
    data["schema_version"] = 1
    del data["dice_history"]

    restored = YatzyGame.deserialize(data)
    assert restored.dice_history == [(1, 2, 3, 4, 5)]
    restored.score(1, Category.SMALL_STRAIGHT)
    scored = next(
        event for event in restored.drain_events() if event.kind is EventKind.TURN_SCORED
    )
    assert scored.data["dice_history"] == [[1, 2, 3, 4, 5]]


def test_duplicate_and_out_of_range_dice_are_rejected_without_mutation() -> None:
    game = solo()
    game.roll(1, [1, 2, 3, 4, 5])
    before = game.serialize()
    for indices in ([], [0, 0], [-1], [5], [True]):
        with pytest.raises(GameError):
            game.reroll(1, indices)
        assert game.hand == tuple(before["hand"])
        assert game.rerolls_used == 0


def test_two_base_rerolls_are_enforced() -> None:
    game = solo(random_source=SequenceRandom())
    game.roll(1)
    game.reroll(1, [0])
    game.reroll(1, [0])
    with pytest.raises(GameError) as error:
        game.reroll(1, [0])
    assert error.value.code is ErrorCode.NO_REROLLS
    with pytest.raises(GameError):
        game.toggle_die(1, 0)


def test_maxi_unused_rerolls_are_banked_and_spent() -> None:
    random_source = SequenceRandom()
    game = solo(Variant.MAXI_YATZY, random_source=random_source)
    game.roll(1)
    game.score(1, Category.ONES)
    assert game.current_player.saved_rerolls == 2
    first_score = next(
        event for event in game.drain_events() if event.kind is EventKind.TURN_SCORED
    )
    assert first_score.data["saved_rerolls"] == 2
    assert first_score.data["saved_reroll_delta"] == 2
    game.roll(1)
    game.reroll(1, [0])
    game.reroll(1, [0])
    game.reroll(1, [0])
    assert game.current_player.saved_rerolls == 1
    game.score(1, Category.TWOS)
    assert game.current_player.saved_rerolls == 1
    second_score = next(
        event for event in game.drain_events() if event.kind is EventKind.TURN_SCORED
    )
    assert second_score.data["saved_rerolls"] == 1
    assert second_score.data["saved_reroll_delta"] == -1


def test_leave_current_player_zeroes_card_and_skips_turn() -> None:
    random_source = SequenceRandom([1, 2])
    game = YatzyGame(1, random_source=random_source)
    game.join(2)
    game.start(1)
    current = game.current_player
    other = game.players[1]
    current.scorecard.commit([1, 2, 3, 4, 5], Category.CHANCE)
    game.leave(current.player_id)
    assert not current.active
    assert current.scorecard.filled
    assert game.current_player is other
    assert game.phase is Phase.AWAITING_ROLL
    game.leave(other.player_id)
    assert game.phase is Phase.FINISHED


def test_owner_is_transferred_when_leaving_active_game() -> None:
    game = YatzyGame(1, random_source=SequenceRandom([1, 2, 3, 1, 2]))
    game.join(2)
    game.join(3)
    game.start(1)
    game.leave(1)
    assert game.owner_id in (2, 3)
    assert game.owner_id != 1
    assert any(event.kind.value == "owner_changed" for event in game.drain_events())


def test_owner_leaving_lobby_cancels_but_other_leave_does_not() -> None:
    game = YatzyGame(1)
    game.join(2)
    game.leave(2)
    assert game.phase is Phase.LOBBY
    assert list(game.player_map) == [1]
    game.leave(1)
    assert game.phase is Phase.CANCELLED


def test_timeout_allows_another_player_to_manage_game() -> None:
    clock = [0.0]
    game = YatzyGame(1, timeout=10, clock=lambda: clock[0])
    game.join(2)
    with pytest.raises(GameError) as error:
        game.cancel(2)
    assert error.value.code is ErrorCode.OWNER_ONLY
    assert error.value.parameters["seconds"] == 10
    clock[0] = 11
    game.cancel(2)
    assert game.phase is Phase.CANCELLED


def test_kick_requires_privileges_and_supports_self_kick() -> None:
    game = YatzyGame(1, random_source=SequenceRandom([1, 2]))
    game.join(2)
    game.start(1)
    assert game.current_player.player_id == 2
    with pytest.raises(GameError):
        game.kick(2, 1)
    game.kick(2, 2)
    assert not game.player_map[2].active


@pytest.mark.parametrize("variant", list(Variant))
def test_complete_solo_games(variant: Variant) -> None:
    game = solo(variant)
    dice = [1, 2, 3, 4, 5] + ([6] if variant.maxi else [])
    turns = 0
    while game.phase.active:
        game.roll(1, dice)
        option = game.score_options(1)[0]
        game.score(1, option.category)
        turns += 1
    assert turns == variant.round_count
    assert game.phase is Phase.FINISHED
    assert game.current_player.scorecard.filled
    assert game.standings[0].player_id == 1


def test_midturn_json_round_trip_preserves_everything() -> None:
    random_source = SequenceRandom([6])
    game = solo(Variant.MAXI_YATZY)
    game.current_player.saved_rerolls = 3
    game.roll(1)
    game.reroll(1, [0])
    game.reroll(1, [0])
    game.reroll(1, [0])
    game.toggle_die(1, 2)
    restored = YatzyGame.from_json(game.to_json(), random_source=random_source)
    assert restored.serialize() == game.serialize()
    assert restored.reroll(1) == restored.hand
    assert restored.current_player.saved_rerolls == 1
    assert restored.reroll_selection == set()
    json.dumps(restored.serialize())


def test_deserialization_rejects_inconsistent_state() -> None:
    game = solo()
    data = game.serialize()
    data["schema_version"] = 99
    with pytest.raises(ValueError):
        YatzyGame.deserialize(data)
    data = game.serialize()
    data["phase"] = Phase.AWAITING_ACTION.value
    with pytest.raises(ValueError):
        YatzyGame.deserialize(data)
    data = game.serialize()
    data["phase"] = Phase.LOBBY.value
    data["hand"] = [1, 2, 3, 4, 5]
    with pytest.raises(ValueError):
        YatzyGame.deserialize(data)
    data = game.serialize()
    data["players"].append(data["players"][0])
    with pytest.raises(ValueError):
        YatzyGame.deserialize(data)
    data = game.serialize()
    data["dice_history"] = [[1, 2, 3, 4, 5]]
    with pytest.raises(ValueError):
        YatzyGame.deserialize(data)
