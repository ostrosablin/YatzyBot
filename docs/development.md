# Development

## Requirements and setup

Use Python 3.11 or newer. From the repository root:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ./libyatzy -e ./libyatzyai -e '.[tests,linting]'
```

Editable installs keep the three packages aligned with the working tree. The pytest configuration also adds the repository root and package roots to `pythonpath`.

To run the application:

```bash
export YATZYBOT_TOKEN='your-telegram-bot-token'
python -m yatzybot
```

Use a test bot token for development. See [operations](operations.md) for all settings.

## Verification

Run the complete suite and strict type checks before finishing a change:

```bash
pytest
mypy libyatzy/libyatzy libyatzyai/libyatzyai yatzybot
```

Useful focused commands:

```bash
pytest tests/test_rules.py tests/test_game.py
pytest tests/test_ai_contract.py tests/test_ai_strategy.py
pytest tests/test_service.py tests/test_bot_integration.py
pytest tests/test_i18n.py
pytest -q
```

There is no separately configured formatter or linter in `pyproject.toml`. Match surrounding code and rely on strict mypy plus the test suite.

## Test conventions

The root suite covers all packages. `tests/conftest.py` provides:

- an in-memory, connected `Database`;
- a `GameService` using deterministic randomness;
- `alice`, `bob`, and `carol` identities;
- `SequenceRandom`, which supplies predetermined die values and then a deterministic fallback.

pytest-asyncio is in auto mode with function-scoped async fixtures. Existing async tests may use `@pytest.mark.asyncio`; follow the style of the module being changed.

Use seeded `random.Random` instances for noisy controllers. Mock Telegram-facing collaborators rather than requiring network access. For service changes, assert both returned `ActionOutcome` values and persisted snapshots. A failed operation should not increment the revision or alter saved engine state.

### Coverage by area

| Area | Primary test modules |
| --- | --- |
| Rules, state, validation, JSON | `test_rules.py`, `test_game.py`, `test_fuzzing.py` |
| AI contracts and strategy | `test_ai_contract.py`, `test_ai_strategy.py` |
| Service transactions and restarts | `test_service.py`, `test_bot_integration.py` |
| Handlers, panels, screens | `test_handlers.py`, `test_panels.py`, `test_screens.py` |
| Translation and plurals | `test_i18n.py` |
| Configuration and throttling | `test_config.py`, `test_telegram_limits.py` |

## Localization workflow

English source strings are message IDs. Call `Translator.gettext()` for regular messages and `Translator.ngettext()` for plurals. Use `N_()` to mark dynamically selected strings, such as catalog labels, without translating them during import.

After adding or changing a user-facing string:

```bash
pybabel extract -F babel.cfg -k N_ -o yatzybot/locales/messages.pot yatzybot
pybabel update -i yatzybot/locales/messages.pot -d yatzybot/locales
```

Review `yatzybot/locales/ru/LC_MESSAGES/messages.po`, resolve new or fuzzy entries, and preserve all `{placeholder}` names and HTML tags. Then compile and test:

```bash
pybabel compile -d yatzybot/locales
pytest tests/test_i18n.py
```

The `.pot`, `.po`, and compiled `.mo` outputs belong together in the change. The i18n tests check complete Russian translations, placeholder equality, plural forms, dynamic labels, and help pages.

## Common change workflows

### Change scoring or a game rule

1. Update `libyatzy/rules.py` or `scoreboard.py`.
2. Add scoring edge cases for every affected variant, including zero scores and bonuses where relevant.
3. Update engine state transitions in `game.py` only if the rule affects legal actions.
4. Check AI statistics and evaluation assumptions; category means and maximums are derived from engine rules.
5. Update localized help if user-visible rules changed.
6. Run engine, AI, and full integration tests.

### Change persisted engine state

1. Treat `YatzyGame.SCHEMA_VERSION` and `Database` schema as compatibility boundaries.
2. Update serialization and strict deserialization together.
3. Add round-trip and malformed-state tests.
4. Provide an explicit migration or compatibility plan for existing saves.
5. Exercise a database restart through the integration tests.

### Add a callback or panel action

1. Define the action/payload in `keyboards.py` and keep packed callback data at most 64 bytes.
2. Route it in `handlers.py`.
3. Apply game mutations through `GameService`, including revision checks.
4. Render the new state in `screens.py` and localize all text.
5. Test successful, unauthorized, stale, and malformed-callback paths.

### Change computer players

1. Preserve the `Controller` protocol and legal-action adapter.
2. Inject randomness for reproducibility.
3. Add contract tests before tuning strategy expectations.
4. Check blocking planning cost; bot integration runs decisions in a worker thread.
5. If lobby availability changes, update `ACTIVE_DIFFICULTIES`, labels, catalogs, and bot integration tests.

## Documentation

Keep `README.md`, these docs, and `AGENTS.md` aligned with actual commands and behavior. Do not document planned functionality as available. When configuration changes, update both `README.md` and `docs/operations.md`.
