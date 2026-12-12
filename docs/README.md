# YatzyBot documentation

YatzyBot is a bilingual Telegram bot for Yatzy and Yahtzee, built around an independent game engine and a separate decision-making library.

## Guides

- [Architecture](architecture.md): package responsibilities, request flow, persistence, panels, outbox delivery, and recovery.
- [Game engine](game-engine.md): variants, state transitions, scoring, events, randomness, serialization, and library usage.
- [Computer players](ai.md): controller API, legal actions, difficulty levels, turn planning, and position evaluation.
- [Development](development.md): environment setup, tests, strict typing, localization, and common change workflows.
- [Deployment and operations](operations.md): installation, configuration, startup, storage, recovery, and backups.

For a feature summary and quick start, see the [repository README](../README.md). Contributors and coding agents should also read [AGENTS.md](../AGENTS.md).

## Source of truth

The implementation is authoritative for scoring and state rules:

- `libyatzy/libyatzy/rules.py` defines categories, scoring, and upper bonuses.
- `libyatzy/libyatzy/game.py` defines legal state transitions and saved state.
- `yatzybot/config.py` defines environment variables and validation.
- `pyproject.toml` defines installation, test, and strict type-check settings.

Update these guides when those contracts change.
