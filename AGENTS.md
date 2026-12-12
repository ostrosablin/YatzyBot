# AGENTS.md

Guidance for coding agents and contributors working in this repository.

## Project overview

YatzyBot is a Python 3.11+ Telegram bot for solo and multiplayer Yatzy/Yahtzee. It supports five game variants, English and Russian, computer players, and SQLite-backed recovery.

The repository contains three installable packages:

- `libyatzy/libyatzy/`: transport-independent rules, game state, events, scoring, randomness, and JSON serialization.
- `libyatzyai/libyatzyai/`: legal-action adapters, random controllers, dice statistics, and heuristic/expectimax decision-making.
- `yatzybot/`: aiogram handlers, screens, localization, SQLite persistence, transactional services, Telegram delivery, and bot-turn execution.
- `tests/`: the shared pytest suite for all three packages.

See `docs/README.md` for the documentation map.

## Setup and common commands

Run commands from the repository root.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ./libyatzy -e ./libyatzyai -e '.[tests,linting]'
```

Validation:

```bash
pytest
mypy libyatzy/libyatzy libyatzyai/libyatzyai yatzybot
```

Run a focused test while iterating:

```bash
pytest tests/test_game.py
pytest tests/test_service.py::test_failed_action_does_not_change_saved_state
```

Run the bot locally:

```bash
export YATZYBOT_TOKEN='your-telegram-bot-token'
python -m yatzybot
```

The `yatzybot` console command is equivalent. Configuration is documented in `docs/operations.md`.

## Architectural boundaries

Preserve the dependency direction: `yatzybot` -> `libyatzyai` -> `libyatzy`.

- Keep `libyatzy` independent of Telegram, aiogram, SQLite, Babel, and `libyatzyai`. It has no runtime dependencies.
- Keep controllers in `libyatzyai` stateless with respect to a decision. They may inspect a game and return an action, but transport and persistence belong to the bot.
- Keep display names, usernames, chat locales, message IDs, and inline keyboards out of the engine. The engine stores stable integer player IDs and `PlayerKind`.
- Route persisted bot actions through `GameService`; do not mutate a deserialized game and save it independently of the service transaction.
- Construct runtime dependencies in `yatzybot/__main__.py` and pass them into collaborators. Tests replace randomness, controllers, clocks, and Telegram calls.

## Engine invariants

- Enforce phase, actor, turn ownership, dice, and category rules in `YatzyGame` and `Scorecard`, not only in handlers.
- Use `GameError` with an `ErrorCode` for expected illegal actions. The service converts these into user-facing notices.
- Dice are stored sorted, and reroll selection contains positional indices. Account for reordering when changing selection logic.
- Inject `RandomSource` for engine randomness. Production uses `SecureRandomSource`; tests use `tests/conftest.py::SequenceRandom`.
- Drain engine events only when their projected notices will be persisted in the same transaction. Draining clears the pending event queue.
- Preserve JSON round trips. `YatzyGame.SCHEMA_VERSION` is part of the saved-data contract; any format change needs validation, round-trip tests, and an explicit compatibility or migration strategy.
- Validate deserialized data at the engine boundary rather than assuming SQLite contents are well formed.

## Bot, persistence, and delivery invariants

- Use `Database.transaction()` for writes that must commit together. It serializes transactions and uses `BEGIN IMMEDIATE`.
- Preserve the `games.revision` optimistic-concurrency check. Callbacks from stale panels must not apply an action to a newer state.
- Update game JSON, lifecycle, players, panel state, and outbox notices atomically in `GameService`.
- Keep panel `desired_revision`, `rendered_revision`, and `content_hash` semantics intact; recovery relies on them to find incomplete rendering.
- Use `PanelManager` and `TelegramRateLimiter` for Telegram operations covered by delivery and throttling. Handle `RetryAfter`, network failures, forbidden chats, and deleted messages through the existing paths.
- Outbox claims prevent concurrent workers from intentionally sending the same entry, but a crash between sending and marking sent can still duplicate a notice.
- The current connection and in-process locks assume one bot process per database. Do not introduce multi-process delivery without redesigning coordination.
- Keep callback data within Telegram's 64-byte limit and test changes to `GameCallback` or keyboard payloads.

## AI guidelines

- Use `legal_actions()` and `apply_action()` as the controller/engine adapter; add new action types to both.
- `HeuristicController` ranks actions deterministically before applying difficulty noise. Hard and Very Hard have zero noise; Easy and Medium use injected `random.Random` instances when deterministic tests need them.
- Telegram currently exposes Easy, Medium, and Hard through `ACTIVE_DIFFICULTIES`. Very Easy and Very Hard remain library-level difficulties unless the UI is deliberately changed.
- Expensive controller decisions run in `asyncio.to_thread()` in `BotRunner`. Keep blocking AI computation out of the event loop.
- Test both decision quality/contracts and integration with revision-checked bot actions. Do not rely solely on a controller returning a syntactically valid action.

## Localization

- English message IDs are the translation keys. Use `Translator.gettext()` or `ngettext()` for user-facing text.
- Use `N_()` for dynamically selected message IDs so Babel extracts them without translating at import time.
- Keep HTML markup and `{placeholder}` names intact in every plural form and translation.
- After changing user-facing strings, run:

```bash
pybabel extract -F babel.cfg -k N_ -o yatzybot/locales/messages.pot yatzybot
pybabel update -i yatzybot/locales/messages.pot -d yatzybot/locales
pybabel compile -d yatzybot/locales
```

Review updated `.po` files for missing or fuzzy translations. Commit the template, translated catalog, and compiled `.mo` file together.

## Style and tests

- Match the existing Python style: `from __future__ import annotations`, precise type annotations, dataclasses with `slots=True` where appropriate, and `StrEnum`/`IntEnum` for stable values.
- `mypy` is strict. Avoid untyped decorators, unchecked `Any`, and broad exception suppression.
- pytest-asyncio runs in auto mode; use the existing async fixtures and in-memory SQLite database.
- Prefer deterministic tests. Inject dice sequences, clocks, and seeded controller RNGs instead of sleeping or depending on production randomness.
- Add or update tests for every behavior change. Cover successful behavior and rejection paths, plus serialization/restart coverage when persisted state changes.
- Run the full suite and strict mypy before finishing a code change. Run relevant Babel commands and i18n tests for string changes.

## Documentation and workspace hygiene

- Update `README.md` or the relevant file in `docs/` when commands, configuration, architecture, or public behavior changes.
- Update this file when contributor workflows or architectural rules change.
- Do not commit `.env`, tokens, SQLite databases/WAL files, virtual environments, caches, or build output.
- Preserve unrelated user changes in the working tree. Keep edits scoped to the requested change.
