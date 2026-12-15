# Architecture

## Package boundaries

The dependency direction is:

```text
Telegram update
      |
      v
yatzybot  ------>  libyatzyai  ------>  libyatzy
   |                                      ^
   +--------------------------------------+
```

- **`libyatzy`** owns game rules and state. It has no runtime dependencies and knows nothing about Telegram, SQLite, display names, or localization.
- **`libyatzyai`** adapts engine states to actions and chooses among them. It depends only on `libyatzy` and the Python standard library.
- **`yatzybot`** adapts Telegram updates to service operations, persists engine state, renders localized panels, and delivers notices.

Player identity is deliberately split. The engine stores integer player IDs and whether a player is human or a bot. `yatzybot` resolves names, usernames, and chat language when rendering.

## Runtime composition

`yatzybot/__main__.py` wires the application:

1. `Settings.from_env()` reads and validates configuration.
2. `Database.connect()` opens SQLite and creates the schema.
3. `GameService` owns transactional game operations.
4. `PanelRenderer`, `PanelManager`, and `TelegramRateLimiter` own presentation and Telegram I/O.
5. `BotRunner` executes computer turns.
6. The aiogram dispatcher polls Telegram while panel and bot recovery loops run in background tasks.

On shutdown, the recovery tasks are cancelled and the database and Telegram session are closed.

## Update and action flow

`yatzybot/handlers.py` handles `/start`, `/status`, `/help`, `/language`, and `GameCallback` inline callbacks. A typical game callback follows this path:

1. Resolve the chat locale and Telegram user identity.
2. Decode the callback action, game ID, revision, and optional value.
3. Call the corresponding `GameService` method.
4. Convert any `GameError` or `ServiceError` into a localized notice.
5. Deliver pending outbox notices and publish the current panel.
6. Answer the callback query, showing an alert if the action failed.
7. Invoke `BotRunner` if the new state has a computer turn.

The callback's revision must match the stored game revision. A successful mutation increments it, so a delayed or repeated callback from an old panel is rejected as stale.

## Transactional game service

`GameService` deserializes the engine, applies the requested operation, and saves the resulting state. After a roll or reroll, it automatically scores the category when no rerolls remain and exactly one scoring option is available. The automatic-move explanation and scoring result share the same transaction and outbox entry. Its main mutation path, `_execute()`, performs these writes in one `Database.transaction()`:

- updated engine JSON and lifecycle;
- incremented game revision;
- synchronized game players;
- updated panel view and desired revision;
- projected engine events appended to the outbox.

Expected game errors leave the saved state and revision unchanged. Per-chat asyncio locks and a database transaction lock serialize local mutations; SQLite `BEGIN IMMEDIATE` provides the write transaction.

## SQLite model

The schema in `yatzybot/db.py` contains:

| Table | Purpose |
| --- | --- |
| `chats` | Chat language and timestamps |
| `users` | Telegram display identity and bot fallback names |
| `games` | Serialized engine, lifecycle, revision, engine version, and timestamps |
| `game_players` | Players, kinds, join order, and active status |
| `panels` | Telegram message ID, UI state, rendering revisions, and content hash |
| `outbox` | Pending or retryable localized-event payloads and delivery status |

A partial unique index permits only one lobby or active game per chat. Finished and cancelled games remain in the database. Foreign keys cascade game deletion to players, panels, and outbox rows. File databases use WAL mode and a five-second busy timeout.

## Panels and presentation

`PanelRenderer` converts a `Snapshot` into HTML text and an inline keyboard. `UiState` stores navigation such as the current screen, page, scorecard player, and confirmation target.

`PanelManager` compares desired and rendered revisions and hashes rendered content to avoid redundant edits. Depending on the operation, it edits an existing panel or sends a replacement and deletes superseded messages. Refresh always sends a replacement, even when the content is unchanged. If a panel was deleted or cannot be edited, it sends a new one. `/status` forces recovery of the current panel.

## Event projection and outbox delivery

The engine emits typed `GameEvent` values. `yatzybot/events.py` projects them into transport-level `Notice` objects before the engine event queue is drained. Start events retain every turn-order roll for rendering ties and position selection. Scoring events include the turn's dice history and the player's serialized scorecard, so the persisted notice can render a complete turn summary. Maxi scoring notices also show the saved-reroll total and its net change. Notices are persisted as JSON and rendered later using the chat's current locale and player names.

Delivery uses a database claim lease so another worker does not intentionally claim the same entry. The manager handles:

- `TelegramRetryAfter` with the requested delay;
- network errors with capped exponential backoff;
- forbidden or bad-request failures by pausing delivery for that chat or entry;
- long notice batches by splitting them into chunks.

A process crash after Telegram accepts a message but before the outbox row is marked sent can cause a duplicate on recovery.

## Computer turns

`BotRunner` reads snapshots and asks a controller to choose an action. Expensive planning runs in a worker thread. The action is then applied through `GameService.apply_bot_action()` with the snapshot revision, giving bot moves the same stale-state protection as human callbacks. After publishing each action, the runner waits for `YATZYBOT_BOT_ACTION_DELAY` seconds (5 by default) so intermediate dice states remain visible. Per-game locks prevent overlapping runs for one game.

## Restart recovery

Two periodic recovery paths run while the bot is online:

- Panel recovery finds dirty panels and pending outbox entries, then retries delivery and rendering.
- Bot recovery finds active games whose current player is a bot and resumes their turns.

Because the engine JSON includes the current phase, hand, reroll selection, scores, and pending events, active games survive process restarts without a separate turn log.
