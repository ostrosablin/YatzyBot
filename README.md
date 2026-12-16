# YatzyBot

YatzyBot is a bilingual Telegram bot for solo and multiplayer Yatzy/Yahtzee. It supports:

- Yatzy, Yahtzee, Forced Yatzy, Maxi Yatzy, and Forced Maxi Yatzy.
- English and Russian through Babel, including Russian plural forms.
- Inline keyboards for lobby management, sorted dice selection, rerolls, scoring, help, and scorecards. Scoring hints rank category yield relative to its maximum, with a direct button for strong moves.
- Computer players with deterministic Hard (0.0 noise) and calibrated Medium (0.25) / Easy (0.55) levels, persistent difficulty, configurable action pacing, and automatic turn recovery.
- Per-player, mobile-friendly scorecards with aligned monospace values and separated upper/lower sections.
- Turn summaries with the complete dice history and the player's updated scorecard.
- Secure local dice generation with number emojis; no Telegram `send_dice` calls.
- SQLite recovery of active games, panel state, and pending notices after a restart.
- A sliding-window Telegram rate limiter with `RetryAfter` handling.

Official copy of this bot runs as @YahtzeeYatzyBot in Telegram.

## Architecture

The three top-level packages have separate responsibilities:

- `libyatzy/` is the independent game engine. It contains rules, scorecards, the state machine, typed events, injected randomness, and versioned JSON serialization. It imports no Telegram or bot code.
- `libyatzyai/` contains stateless controllers, exact dice-distribution and turn expectimax calculations, upper-bonus and reroll-bank valuation, opponent-aware expected-place equity, variant-specific joker handling, and a uniform legal-action dummy for benchmarks.
- `yatzybot/` contains aiogram handlers, inline screens, Babel catalogs, SQLite repositories, transactional game services, panel recovery, and outbox delivery.

Player names and chat locales belong to the bot. The engine stores only stable player IDs, player kinds, and game state.

## Install and run

Python 3.11 or newer is required.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ./libyatzy -e ./libyatzyai -e '.[tests]'
export YATZYBOT_TOKEN='your-telegram-bot-token'
python -m yatzybot
```

The console script `yatzybot` is equivalent to `python -m yatzybot`.

Use `/start` to open the game menu. `/status` restores the current panel, `/help` opens contextual rules, and `/language` changes the chat language. Gameplay itself uses inline buttons.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `YATZYBOT_TOKEN` | required | Telegram bot token |
| `YATZYBOT_DB_PATH` | `yatzybot.db` | SQLite database path |
| `YATZYBOT_TIMEOUT` | `1800` | Inactivity timeout in seconds before other players can manage a game |
| `YATZYBOT_MAX_BOTS` | `5` | Maximum computer players per lobby (0–999) |
| `YATZYBOT_BOT_ACTION_DELAY` | `5` | Pause in seconds after every computer action; 0 disables it |
| `YATZYBOT_GROUP_RATE_LIMIT` | `20` | Content messages per group window |
| `YATZYBOT_GROUP_RATE_WINDOW` | `60` | Group rate-window duration in seconds |
| `YATZYBOT_GROUP_RATE_SOFT_FRACTION` | `0.5` | Window utilization where progressive delays begin |
| `YATZYBOT_RATE_SAFETY_MARGIN` | `0.05` | Extra delay at window boundaries in seconds |
| `YATZYBOT_YATZY_URL_EN` | English Wikipedia Yatzy | External English Yatzy rules |
| `YATZYBOT_YATZY_URL_RU` | Russian Wikipedia dice poker | External Russian Yatzy rules |
| `YATZYBOT_YAHTZEE_URL_EN` | English Wikipedia Yahtzee | External English Yahtzee rules |
| `YATZYBOT_YAHTZEE_URL_RU` | Russian Wikipedia dice poker | External Russian Yahtzee rules |

The database is created automatically. Active games and pending outbox entries are restored on startup; `/status` can also recreate a deleted panel.

## Development

Run the complete test suite and strict type checks:

```bash
pytest
mypy libyatzy/libyatzy libyatzyai/libyatzyai yatzybot
```

Tests cover all scoring variants, joker rules, turn-order ties, reroll banks, state validation, JSON round trips and legacy saves, deterministic AI decisions, Hard-versus-dummy games, bot pacing and recovery, service transactions, callbacks, aligned mobile-sized scorecards, turn-history notices, translations, rate limiting, outbox concurrency, and full multiplayer games across repeated database restarts.

After changing user-facing strings, refresh and compile the catalogs:

```bash
pybabel extract -F babel.cfg -k N_ -o yatzybot/locales/messages.pot yatzybot
pybabel update -i yatzybot/locales/messages.pot -d yatzybot/locales
pybabel compile -d yatzybot/locales
```

`N_()` marks dynamically selected English message IDs for extraction without translating them at import time.

## Credits and license

Thanks to Lik for the bot avatar, testing, and gameplay ideas. The project is licensed under GPLv3; see `LICENSE`.
