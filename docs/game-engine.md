# Game engine

`libyatzy` is the independent source of truth for Yatzy and Yahtzee rules. Its public API is re-exported from `libyatzy/__init__.py`.

## Supported variants

| Variant | Enum value | Dice | Rounds | Upper bonus |
| --- | --- | ---: | ---: | --- |
| Yatzy | `Variant.YATZY` | 5 | 15 | 50 at 63 |
| Yahtzee | `Variant.YAHTZEE` | 5 | 13 | 35 at 63 |
| Forced Yatzy | `Variant.FORCED_YATZY` | 5 | 15 | 50 at 42 |
| Maxi Yatzy | `Variant.MAXI_YATZY` | 6 | 20 | 100 at 84 |
| Forced Maxi Yatzy | `Variant.FORCED_MAXI_YATZY` | 6 | 20 | 100 at 63 |

Forced variants expose only the next unfilled category in scorecard order. Yahtzee uses its own of-a-kind, straight, full-house, and joker/bonus rules. Maxi Yatzy adds six-dice categories and lets unused base rerolls accumulate in a per-player reroll bank.

Use `categories_for(variant)` and `score_category(category, dice, variant)` for rules rather than duplicating category lists or scoring in another package.

## State machine

`YatzyGame.phase` is one of:

```text
LOBBY --start--> AWAITING_ROLL --roll--> AWAITING_ACTION
                     ^                       |
                     |                       | score
                     +---- next turn --------+
                                               |
                                               v
                                          FINISHED

LOBBY or active play --cancel/leave conditions--> CANCELLED or FINISHED
```

In `AWAITING_ACTION`, the current player can toggle dice, reroll a non-empty selection while rerolls remain, or commit an available category. Every turn starts with two base rerolls. Multiplayer turn order is determined by highest rolls, with tied contenders rolling again.

The engine validates the actor, current phase, current turn, player activity, dice values and indices, and category availability. Expected violations raise `GameError`; inspect `error.code` and `error.parameters` instead of parsing the exception text.

## Minimal usage

```python
from libyatzy import Category, Phase, Variant, YatzyGame

game = YatzyGame(owner_id=1, variant=Variant.YATZY)
game.start(1)
assert game.phase is Phase.AWAITING_ROLL

hand = game.roll(1, dice=(1, 2, 3, 4, 5))
assert hand == (1, 2, 3, 4, 5)

options = game.score_options(player_id=1)
result = game.score(1, Category.CHANCE)
assert result.total == 15
assert game.round == 2
```

Passing dice to `roll()` is useful for deterministic scenarios. Normal bot gameplay omits it and uses the configured `RandomSource`.

For a reroll, select positional indices with `toggle_die()`, `select_all()`, or `clear_selection()`, then call `reroll()`. Alternatively, pass indices directly to `reroll(player_id, indices)`. Hands are sorted after each roll, so index-based UI state must always refer to the current hand.

## Scorecards

`Scorecard.score_options(dice)` returns only legal `ScoreOption` values, sorted by total and then category order. Each option can include:

- the base category score;
- an upper bonus earned by this score;
- a Yahtzee bonus;
- a joker flag.

`Scorecard.commit()` enforces the same options and returns a `ScoreResult`. Totals include upper and Yahtzee bonuses. `filled`, `filled_count`, `upper_bonus_remaining`, `upper_bonus_lost`, and `expected_upper_delta` support rendering and AI evaluation.

Standings use competition ranking: equal totals receive the same place, and player ID provides deterministic ordering within a tie.

## Randomness and time

The constructor accepts:

- `random_source`: an object implementing `randint(lower, upper)`;
- `clock`: a callable returning seconds for activity and owner-timeout checks;
- `timeout`: the inactivity interval after which another active player may perform owner actions.

Production defaults to `SecureRandomSource`, based on `secrets`, and `time.time`. Tests should inject deterministic implementations. The same dependencies can be supplied again during deserialization because they are not serialized.

## Events

The engine records `GameEvent` values for game creation, joins, starts, turns, rolls, scoring, departures, ownership changes, and game completion. `GAME_STARTED` includes every turn-order roll so integrations can show tie-breaking and the selection of each position. `TURN_SCORED` includes the complete dice history and the player's updated scorecard for persistent turn summaries; in Maxi variants it also includes the resulting reroll bank and its net change during the turn. `drain_events()` returns and clears the queue.

The bot projects and persists notices before serializing the game in the same transaction. Other integrations should follow the same rule: once events are drained, the integration owns their delivery or storage.

## Persistence

`serialize()` returns JSON-compatible data; `to_json()` produces stable, sorted JSON. Restore with:

```python
payload = game.to_json()
restored = YatzyGame.from_json(payload, random_source=my_random_source)
```

Saved state includes the schema version, variant, owner, players and scorecards, current turn, round, hand, dice history, selected dice, reroll counts, activity timing, and undrained events. Deserialization validates these invariants and rejects unsupported schema versions.

`SCHEMA_VERSION` is 2. Version 1 saves remain supported: when their absent dice history is restored, the current hand becomes the sole known state. Saving the restored game upgrades it to version 2.

Random sources and clocks must be injected again after loading. Consumers should treat `SCHEMA_VERSION` as a compatibility contract and test both old supported fixtures and new round trips whenever the format evolves.
