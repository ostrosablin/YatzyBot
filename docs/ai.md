# Computer players

`libyatzyai` provides legal-action adapters and stateless controllers for `libyatzy`. The Telegram bot uses the same public API that library consumers and tests use.

## Actions and controllers

Three immutable action types cover a turn:

- `RollAction()` rolls at the start of a turn.
- `RerollAction(indices)` rerolls the selected positional dice.
- `ScoreAction(category)` commits a score category.

`legal_actions(game)` enumerates actions for the current phase. `apply_action(game, action)` applies one through the engine, preserving all validation. `clone_game(game)` creates an independent copy through serialization.

A controller implements:

```python
from libyatzy import YatzyGame
from libyatzyai import Action

class Controller:
    def choose_action(self, game: YatzyGame, player_id: int) -> Action:
        ...
```

The player must be the current player. Controllers return a decision; the caller owns mutation, persistence, and delivery.

## Choosing an action

```python
from libyatzy import Variant, YatzyGame
from libyatzyai import Difficulty, HeuristicController, apply_action

game = YatzyGame(1, Variant.YATZY)
game.start(1)
controller = HeuristicController(Difficulty.HARD)

while not game.is_finished:
    action = controller.choose_action(game, game.current_player.player_id)
    apply_action(game, action)
```

`RandomController` uniformly selects from all legal actions and is useful as a benchmark baseline. Both controllers accept an injected `random.Random` where their behavior uses randomness.

## Difficulty levels

| Difficulty | Noise | Telegram lobby |
| --- | ---: | --- |
| Very Easy | 1.0 | Not exposed |
| Easy | 0.55 | Exposed |
| Medium | 0.25 | Exposed |
| Hard | 0.0 | Exposed |
| Very Hard | 0.0; deeper horizon | Not exposed |

`HeuristicController` first ranks legal choices by equity. For noisy levels, it normalizes each action's equity across the current candidate set and adds Gaussian noise. Pass a seeded `random.Random` for reproducible tests. Zero-noise choices use equity and a stable action key for deterministic tie-breaking.

Telegram bot IDs encode difficulty and a sequence number as negative integers. `yatzybot/bot_players.py` owns that encoding and display labels; the AI library only sees the difficulty selected by `BotRunner`.

## Dice distributions

`dice_space(dice_count)` enumerates sorted, non-distinct hands and keeper multisets. It also stores each hand's exact probability weight, accounting for the number of ordered permutations. The cache has separate five- and six-dice spaces.

`category_statistics(variant, category, rerolls=2)` performs optimal current-turn score maximization over the initial roll and a configurable number of rerolls, returning mean and variance. These statistics support projections of unfilled categories; they do not represent a solved full-game strategy. Regular Maxi Yatzy lower-category projections use five rerolls to account for the reroll bank, while upper-category variance retains the regular two-reroll model.

## Turn planning

`TurnPlanner` performs expectimax within the current turn:

- Hard uses a horizon of up to three available rerolls.
- Very Hard uses up to four, which matters when a Maxi Yatzy reroll bank provides extra rolls.
- Each scoring option is valued with `PositionEvaluator`.
- Each reroll choice is valued by exact averaging over subsequent dice outcomes.
- Score and reroll actions are returned together as a sorted `RankedAction` list.

The planner caches score options, score equity, and keeper-layer values for one decision. Construct a new planner for a new game state rather than retaining it across mutations.

## Position evaluation

`PositionEvaluator` projects the current player and opponents using open-category means and variances. It also accounts for:

- probability and value of the upper bonus, projected at the per-category pace required by the bonus target in regular Yatzy and Maxi Yatzy;
- saved Maxi Yatzy rerolls;
- correlation among selected Maxi categories;
- possible additional Yahtzee bonuses.

In solo play, equity is projected mean score. Against opponents, it estimates expected match points from pairwise normal approximations, with a small score-based fallback for nearly lost positions. This makes reroll and scoring decisions sensitive to opponent position without searching the remaining full game.

The Telegram quick scoring recommendation ranks legal scoring options with the same position evaluator. It therefore accounts for category opportunity cost, upper-section bonuses, and saved rerolls instead of relying on immediate points or the percentage of a category's maximum alone.

## Bot integration

`BotRunner` maps a bot player ID to a controller, runs `choose_action()` in `asyncio.to_thread()`, and passes the result to `GameService.apply_bot_action()`. The service checks the expected revision before committing. After every action, the runner publishes notices and panels, then continues while the current player is a bot.

When changing the AI, test at three levels:

1. action enumeration and engine application;
2. deterministic ranking or seeded controller choices;
3. bot integration, including a restart or stale revision where relevant.
