from __future__ import annotations

import json
from time import time
from typing import Any

import aiosqlite
from libyatzy import YatzyGame

from .models import (
    GameRecord,
    Lifecycle,
    Notice,
    OutboxRecord,
    PanelRecord,
    PlayerIdentity,
    UiState,
)


def _game_from_row(row: aiosqlite.Row) -> GameRecord:
    return GameRecord(
        game_id=row["game_id"],
        chat_id=row["chat_id"],
        engine_data=json.loads(row["engine_json"]),
        lifecycle=Lifecycle(row["lifecycle"]),
        revision=row["revision"],
        engine_version=row["engine_version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _panel_from_row(row: aiosqlite.Row) -> PanelRecord:
    return PanelRecord(
        game_id=row["game_id"],
        chat_id=row["chat_id"],
        message_id=row["message_id"],
        view=UiState.deserialize(json.loads(row["view_json"])),
        desired_revision=row["desired_revision"],
        rendered_revision=row["rendered_revision"],
        content_hash=row["content_hash"],
    )


async def ensure_chat(
    connection: aiosqlite.Connection, chat_id: int, language: str = "en"
) -> None:
    now = time()
    await connection.execute(
        """
        INSERT INTO chats(chat_id, language, created_at, updated_at)
        VALUES (?, ?, ?, ?) ON CONFLICT(chat_id) DO NOTHING
        """,
        (chat_id, language, now, now),
    )


async def get_language(connection: aiosqlite.Connection, chat_id: int) -> str:
    cursor = await connection.execute(
        "SELECT language FROM chats WHERE chat_id = ?", (chat_id,)
    )
    row = await cursor.fetchone()
    return "en" if row is None else row["language"]


async def set_language(
    connection: aiosqlite.Connection, chat_id: int, language: str
) -> None:
    now = time()
    await connection.execute(
        """
        INSERT INTO chats(chat_id, language, created_at, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET language = excluded.language,
            updated_at = excluded.updated_at
        """,
        (chat_id, language, now, now),
    )


async def get_active_game(
    connection: aiosqlite.Connection, chat_id: int
) -> GameRecord | None:
    cursor = await connection.execute(
        """
        SELECT * FROM games
        WHERE chat_id = ? AND lifecycle IN ('lobby', 'active')
        """,
        (chat_id,),
    )
    row = await cursor.fetchone()
    return None if row is None else _game_from_row(row)


async def get_game(
    connection: aiosqlite.Connection, game_id: int
) -> GameRecord | None:
    cursor = await connection.execute(
        "SELECT * FROM games WHERE game_id = ?", (game_id,)
    )
    row = await cursor.fetchone()
    return None if row is None else _game_from_row(row)


async def list_active_games(connection: aiosqlite.Connection) -> list[GameRecord]:
    cursor = await connection.execute(
        """
        SELECT * FROM games WHERE lifecycle IN ('lobby', 'active') ORDER BY game_id
        """
    )
    return [_game_from_row(row) for row in await cursor.fetchall()]


async def insert_game(
    connection: aiosqlite.Connection,
    record: GameRecord,
    panel: PanelRecord,
) -> None:
    cursor = await connection.execute(
        """
        INSERT INTO games(
            chat_id, engine_json, engine_version, lifecycle, revision,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record.chat_id,
            json.dumps(record.engine_data, ensure_ascii=False),
            record.engine_version,
            record.lifecycle.value,
            record.revision,
            record.created_at,
            record.updated_at,
        ),
    )
    if cursor.lastrowid is None:
        raise RuntimeError("SQLite did not return a game id")
    record.game_id = cursor.lastrowid
    panel.game_id = record.game_id
    await insert_panel(connection, panel)


async def save_game(connection: aiosqlite.Connection, record: GameRecord) -> None:
    await connection.execute(
        """
        UPDATE games SET engine_json = ?, engine_version = ?, lifecycle = ?,
            revision = ?, updated_at = ? WHERE game_id = ?
        """,
        (
            json.dumps(record.engine_data, ensure_ascii=False),
            record.engine_version,
            record.lifecycle.value,
            record.revision,
            record.updated_at,
            record.game_id,
        ),
    )


async def upsert_user(
    connection: aiosqlite.Connection, identity: PlayerIdentity
) -> None:
    await connection.execute(
        """
        INSERT INTO users(user_id, full_name, username, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET full_name = excluded.full_name,
            username = excluded.username, updated_at = excluded.updated_at
        """,
        (identity.user_id, identity.full_name, identity.username, time()),
    )


async def sync_game_players(
    connection: aiosqlite.Connection, game_id: int, game: YatzyGame
) -> None:
    await connection.execute(
        "UPDATE game_players SET is_active = 0 WHERE game_id = ?", (game_id,)
    )
    for player in game.players:
        await connection.execute(
            """
            INSERT INTO game_players(game_id, user_id, kind, joined_at, is_active)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(game_id, user_id) DO UPDATE SET
                kind = excluded.kind, is_active = excluded.is_active
            """,
            (
                game_id,
                player.player_id,
                player.kind.value,
                time(),
                int(player.active),
            ),
        )


async def get_player_names(
    connection: aiosqlite.Connection, game_id: int
) -> dict[int, str]:
    cursor = await connection.execute(
        """
        SELECT game_players.user_id, users.full_name
        FROM game_players
        LEFT JOIN users ON users.user_id = game_players.user_id
        WHERE game_players.game_id = ?
        """,
        (game_id,),
    )
    return {
        row["user_id"]: row["full_name"] or f"#{row['user_id']}"
        for row in await cursor.fetchall()
    }


async def insert_panel(connection: aiosqlite.Connection, panel: PanelRecord) -> None:
    await connection.execute(
        """
        INSERT INTO panels(
            game_id, chat_id, message_id, view_json, desired_revision,
            rendered_revision, content_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            panel.game_id,
            panel.chat_id,
            panel.message_id,
            json.dumps(panel.view.serialize()),
            panel.desired_revision,
            panel.rendered_revision,
            panel.content_hash,
        ),
    )


async def get_panel(
    connection: aiosqlite.Connection, game_id: int
) -> PanelRecord | None:
    cursor = await connection.execute(
        "SELECT * FROM panels WHERE game_id = ?", (game_id,)
    )
    row = await cursor.fetchone()
    return None if row is None else _panel_from_row(row)


async def save_panel(connection: aiosqlite.Connection, panel: PanelRecord) -> None:
    await connection.execute(
        """
        UPDATE panels SET chat_id = ?, message_id = ?, view_json = ?,
            desired_revision = ?, rendered_revision = ?, content_hash = ?
        WHERE game_id = ?
        """,
        (
            panel.chat_id,
            panel.message_id,
            json.dumps(panel.view.serialize()),
            panel.desired_revision,
            panel.rendered_revision,
            panel.content_hash,
            panel.game_id,
        ),
    )


async def add_outbox(
    connection: aiosqlite.Connection,
    game_id: int,
    chat_id: int,
    notices: list[Notice],
) -> None:
    if not notices:
        return
    payload = [{"kind": notice.kind, "args": notice.args} for notice in notices]
    await connection.execute(
        """
        INSERT INTO outbox(game_id, chat_id, notices_json, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (game_id, chat_id, json.dumps(payload, ensure_ascii=False), time()),
    )


def _outbox_from_row(row: aiosqlite.Row) -> OutboxRecord:
    return OutboxRecord(
        outbox_id=row["outbox_id"],
        game_id=row["game_id"],
        chat_id=row["chat_id"],
        notices=[
            Notice(kind=item["kind"], args=item["args"])
            for item in json.loads(row["notices_json"])
        ],
        attempts=row["attempts"],
        available_at=row["available_at"],
    )


async def get_pending_outbox(
    connection: aiosqlite.Connection, game_id: int | None = None
) -> list[OutboxRecord]:
    query = "SELECT * FROM outbox WHERE status = 'pending' AND available_at <= ?"
    parameters: list[Any] = [time()]
    if game_id is not None:
        query += " AND game_id = ?"
        parameters.append(game_id)
    query += " ORDER BY outbox_id"
    cursor = await connection.execute(query, parameters)
    return [_outbox_from_row(row) for row in await cursor.fetchall()]


async def claim_outbox(
    connection: aiosqlite.Connection, outbox_id: int, lease_seconds: float
) -> bool:
    now = time()
    cursor = await connection.execute(
        """
        UPDATE outbox SET available_at = ?
        WHERE outbox_id = ? AND status = 'pending' AND available_at <= ?
        """,
        (now + lease_seconds, outbox_id, now),
    )
    return cursor.rowcount > 0


async def release_outbox_claim(
    connection: aiosqlite.Connection, outbox_id: int
) -> None:
    await connection.execute(
        """
        UPDATE outbox SET available_at = 0
        WHERE outbox_id = ? AND status = 'pending'
        """,
        (outbox_id,),
    )


async def mark_outbox_sent(
    connection: aiosqlite.Connection, outbox_id: int
) -> None:
    await connection.execute(
        """
        UPDATE outbox SET status = 'sent', sent_at = ?, last_error = NULL
        WHERE outbox_id = ?
        """,
        (time(), outbox_id),
    )


async def schedule_outbox_retry(
    connection: aiosqlite.Connection, outbox_id: int, delay: float, error: str
) -> None:
    await connection.execute(
        """
        UPDATE outbox SET attempts = attempts + 1, available_at = ?, last_error = ?
        WHERE outbox_id = ?
        """,
        (time() + delay, error[:1000], outbox_id),
    )


async def pause_outbox(
    connection: aiosqlite.Connection, outbox_id: int, error: str
) -> None:
    await connection.execute(
        """
        UPDATE outbox SET status = 'paused', last_error = ? WHERE outbox_id = ?
        """,
        (error[:1000], outbox_id),
    )


async def resume_chat_outbox(connection: aiosqlite.Connection, chat_id: int) -> None:
    await connection.execute(
        """
        UPDATE outbox SET status = 'pending', available_at = 0, last_error = NULL
        WHERE chat_id = ? AND status = 'paused'
        """,
        (chat_id,),
    )


async def list_dirty_panel_ids(connection: aiosqlite.Connection) -> list[int]:
    cursor = await connection.execute(
        """
        SELECT game_id FROM panels WHERE desired_revision != rendered_revision
        ORDER BY game_id
        """
    )
    return [row["game_id"] for row in await cursor.fetchall()]
