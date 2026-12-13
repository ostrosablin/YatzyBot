# Deployment and operations

## Installation

YatzyBot requires Python 3.11 or newer and network access to Telegram's Bot API.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ./libyatzy -e ./libyatzyai -e '.[linting]'
export YATZYBOT_TOKEN='your-telegram-bot-token'
python -m yatzybot
```

For a deployment without development tools, install `-e .` instead of `-e '.[linting]'`. The `yatzybot` console script is equivalent to `python -m yatzybot`.

The bot uses long polling through aiogram; no inbound HTTP webhook server is configured.

## Configuration

All configuration comes from environment variables in `yatzybot/config.py`.

| Variable | Default | Validation and purpose |
| --- | --- | --- |
| `YATZYBOT_TOKEN` | Required | Telegram bot token; startup fails if absent |
| `YATZYBOT_DB_PATH` | `yatzybot.db` | SQLite file path; parent directories are created automatically |
| `YATZYBOT_TIMEOUT` | `1800` | Positive seconds before non-owners may manage an inactive game |
| `YATZYBOT_MAX_BOTS` | `5` | Computer players per lobby, from 0 through 999 |
| `YATZYBOT_BOT_ACTION_DELAY` | `5` | Non-negative pause in seconds after every computer action; 0 disables the pause |
| `YATZYBOT_GROUP_RATE_LIMIT` | `20` | Non-negative content-message limit per group window; 0 disables the group window |
| `YATZYBOT_GROUP_RATE_WINDOW` | `60` | Positive group sliding-window duration in seconds |
| `YATZYBOT_GROUP_RATE_SOFT_FRACTION` | `0.5` | Window utilization where progressive delay starts; strictly between 0 and 1 |
| `YATZYBOT_RATE_SAFETY_MARGIN` | `0.05` | Non-negative extra delay at window boundaries, in seconds |
| `YATZYBOT_YATZY_URL_EN` | English Wikipedia Yatzy | External English Yatzy rules link |
| `YATZYBOT_YATZY_URL_RU` | Russian Wikipedia dice poker | External Russian Yatzy rules link |
| `YATZYBOT_YAHTZEE_URL_EN` | English Wikipedia Yahtzee | External English Yahtzee rules link |
| `YATZYBOT_YAHTZEE_URL_RU` | Russian Wikipedia dice poker | External Russian Yahtzee rules link |

Private-message spacing and the global Telegram interval are currently code defaults in `TelegramRateLimiter`, not environment settings. Disabling the group window does not disable those limits or `RetryAfter` handling.

## Startup and shutdown

Startup opens SQLite, enables foreign keys, creates missing tables and indexes, and starts:

- aiogram long polling;
- panel/outbox recovery every 15 seconds;
- computer-turn recovery every 5 seconds.

Active games, current hands, scorecards, panel state, and pending notices are loaded from SQLite. Users can issue `/status` to recreate a missing panel. Computer turns resume automatically.

The application cancels recovery tasks and closes its database and Telegram session when polling stops. Send a normal termination signal and allow shutdown to complete before replacing or backing up the database.

## Storage and backups

The default database is relative to the process working directory. Set an absolute `YATZYBOT_DB_PATH` when running under a service manager.

For a simple consistent file backup, stop the bot and copy the SQLite database. If taking a live backup, use SQLite's backup mechanism rather than copying only the main file while WAL mode is active. Keep database files and environment files containing the bot token outside source control.

There is one partial unique active-game constraint per chat. Old finished and cancelled game rows are retained; operators can implement retention only with an explicit data-management policy.

## Delivery behavior

The service commits game changes and outbox notices before Telegram delivery. Network and rate-limit failures therefore do not roll back a valid game action. Pending notices and dirty panels are retried by recovery.

A forbidden chat pauses delivery until a forced panel publication, such as `/status`, resumes it. Telegram bad requests pause the affected outbox entry for operator inspection. Logs include startup, recovery, rejected bot actions, and Telegram delivery failures.

Outbox delivery is retry-based. A crash in the small interval after sending and before recording success can send a duplicate notice after restart.

## Process model

The application uses a shared aiosqlite connection and in-memory asyncio locks for game, panel, and bot coordination. Run one bot process for a given database and token. Supporting multiple polling or delivery processes requires external coordination and conflict handling beyond the current design.

## Health checks

After deployment, verify:

1. `/start` opens the menu and `/help` renders both languages.
2. A solo game can roll, reroll, score, and finish.
3. A multiplayer lobby rejects stale callbacks and recovers with `/status`.
4. A computer player completes its turn.
5. Restarting the process preserves an active hand and resumes pending bot turns and notices.
6. Logs contain no repeated database, localization, or Telegram delivery errors.
