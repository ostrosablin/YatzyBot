from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from importlib import metadata
from time import time

from libyatzy import (
    Category,
    ErrorCode,
    GameError,
    Phase,
    PlayerKind,
    Variant,
    YatzyGame,
)
from libyatzy.rng import RandomSource, SecureRandomSource
from libyatzyai import Action, Difficulty, ScoreAction, apply_action

from .bot_players import (
    ACTIVE_DIFFICULTIES,
    bot_display_name,
    bot_number,
    bot_player_id,
)
from .db import Database
from .events import project_events
from .i18n import Localizer, normalize_locale
from .models import (
    ActionOutcome,
    GameRecord,
    Lifecycle,
    Notice,
    PanelRecord,
    PlayerIdentity,
    Screen,
    UiState,
)
from .repository import (
    add_outbox,
    ensure_chat,
    get_active_game,
    get_game,
    get_language,
    get_panel,
    get_player_names,
    insert_game,
    list_active_games,
    save_game,
    save_panel,
    set_language,
    sync_game_players,
    upsert_user,
)


Operation = Callable[[YatzyGame, PanelRecord], object]


class ServiceError(Exception):
    def __init__(self, kind: str, **parameters: object) -> None:
        super().__init__(kind)
        self.notice = Notice(kind, dict(parameters))


@dataclass(slots=True)
class Snapshot:
    record: GameRecord
    panel: PanelRecord
    game: YatzyGame
    names: dict[int, str]
    locale: str

    @property
    def is_bot_turn(self) -> bool:
        return bool(
            self.record.lifecycle == Lifecycle.ACTIVE
            and self.game.current_player.kind is PlayerKind.BOT
        )


class GameService:
    def __init__(
        self,
        database: Database,
        random_source: RandomSource | None = None,
        inactivity_timeout: float = 1800,
        localizer: Localizer | None = None,
        max_bots: int = 5,
    ) -> None:
        if inactivity_timeout <= 0:
            raise ValueError("Inactivity timeout must be positive")
        if max_bots not in range(1000):
            raise ValueError("Maximum bot count must be between 0 and 999")
        self.database = database
        self.random_source = random_source or SecureRandomSource()
        self.inactivity_timeout = inactivity_timeout
        self.max_bots = max_bots
        self.localizer = localizer or Localizer()
        self._locks: dict[int, asyncio.Lock] = {}
        try:
            self.engine_version = metadata.version("libyatzy")
        except metadata.PackageNotFoundError:
            self.engine_version = "unknown"

    def _lock(self, chat_id: int) -> asyncio.Lock:
        return self._locks.setdefault(chat_id, asyncio.Lock())

    def _game(self, record: GameRecord) -> YatzyGame:
        return YatzyGame.deserialize(
            record.engine_data, random_source=self.random_source
        )

    async def initialize_chat(self, chat_id: int, language_code: str | None) -> str:
        locale = normalize_locale(language_code)
        async with self._lock(chat_id), self.database.transaction() as connection:
            await ensure_chat(connection, chat_id, locale)
            return await get_language(connection, chat_id)

    async def snapshot(self, game_id: int) -> Snapshot | None:
        connection = self.database.connection
        record = await get_game(connection, game_id)
        if record is None:
            return None
        panel = await get_panel(connection, game_id)
        if panel is None:
            raise RuntimeError(f"Game {game_id} has no panel")
        game = self._game(record)
        names = await get_player_names(connection, game_id)
        locale = await get_language(connection, record.chat_id)
        translator = self.localizer.translator(locale)
        bots = [player for player in game.players if player.kind is PlayerKind.BOT]
        for player in bots:
            names[player.player_id] = bot_display_name(
                player.player_id,
                numbered=len(bots) > 1,
                fallback=names.get(player.player_id),
                translator=translator,
            )
        return Snapshot(
            record=record,
            panel=panel,
            game=game,
            names=names,
            locale=locale,
        )

    async def active_snapshot(self, chat_id: int) -> Snapshot | None:
        record = await get_active_game(self.database.connection, chat_id)
        return None if record is None else await self.snapshot(record.game_id)

    async def create_lobby(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        variant: Variant | str,
    ) -> ActionOutcome:
        try:
            variant = Variant(variant)
        except ValueError:
            return ActionOutcome(False, None, errors=[Notice("unknown_action")])
        async with self._lock(chat_id), self.database.transaction() as connection:
            await ensure_chat(connection, chat_id)
            await upsert_user(connection, identity)
            existing = await get_active_game(connection, chat_id)
            if existing is not None:
                return ActionOutcome(
                    False,
                    existing.game_id,
                    existing.revision,
                    errors=[Notice("game_in_progress")],
                )
            game = YatzyGame(
                identity.user_id,
                variant,
                timeout=self.inactivity_timeout,
                random_source=self.random_source,
            )
            notices = project_events(game.drain_events())
            now = time()
            lifecycle = self._lifecycle(game.phase)
            record = GameRecord(
                game_id=0,
                chat_id=chat_id,
                engine_data=game.serialize(),
                lifecycle=lifecycle,
                revision=1,
                engine_version=self.engine_version,
                created_at=now,
                updated_at=now,
            )
            panel = PanelRecord(
                game_id=0,
                chat_id=chat_id,
                message_id=None,
                view=UiState(player_id=identity.user_id),
            )
            await insert_game(connection, record, panel)
            await sync_game_players(connection, record.game_id, game)
            await add_outbox(connection, record.game_id, chat_id, notices)
            return ActionOutcome(
                True, record.game_id, record.revision, True, replace=True
            )

    @staticmethod
    def _lifecycle(phase: Phase) -> Lifecycle:
        if phase is Phase.LOBBY:
            return Lifecycle.LOBBY
        if phase is Phase.FINISHED:
            return Lifecycle.FINISHED
        if phase is Phase.CANCELLED:
            return Lifecycle.CANCELLED
        return Lifecycle.ACTIVE

    @staticmethod
    def _next_view(
        view: UiState,
        game: YatzyGame,
        previous_phase: Phase,
        previous_player: int,
    ) -> UiState:
        view.confirm_action = None
        view.confirm_target = None
        view.return_screen = None
        if game.phase.ended:
            view.screen = Screen.GAME
        elif (
            previous_phase is not game.phase
            or previous_player != game.current_player.player_id
        ):
            view.screen = Screen.GAME
            view.page = 0
        view.player_id = game.current_player.player_id if game.phase.active else None
        return view

    @staticmethod
    def _apply_automatic_move(game: YatzyGame) -> Notice | None:
        if game.phase is not Phase.AWAITING_ACTION or game.can_reroll():
            return None
        options = game.score_options(game.current_player.player_id)
        if len(options) != 1:
            return None
        option = options[0]
        game.score(game.current_player.player_id, option.category)
        return Notice("automatic_move", {"category": option.category.value})

    async def _execute(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        operation: Operation,
        game_id: int,
        revision: int,
        *,
        replace: bool = False,
    ) -> ActionOutcome:
        async with self._lock(chat_id), self.database.transaction() as connection:
            await upsert_user(connection, identity)
            record = await get_game(connection, game_id)
            if (
                record is None
                or record.chat_id != chat_id
                or record.lifecycle not in (Lifecycle.LOBBY, Lifecycle.ACTIVE)
            ):
                return ActionOutcome(False, game_id, errors=[Notice("no_game")])
            if revision != record.revision:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=[Notice("stale")],
                )
            panel = await get_panel(connection, record.game_id)
            if panel is None:
                raise RuntimeError(f"Game {record.game_id} has no panel")
            game = self._game(record)
            previous_phase = game.phase
            previous_player = game.current_player.player_id
            try:
                operation(game, panel)
            except GameError as error:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=[Notice(error.code.value, error.parameters)],
                )
            except ServiceError as error:
                return ActionOutcome(
                    False,
                    record.game_id,
                    record.revision,
                    errors=[error.notice],
                )
            automatic_move = self._apply_automatic_move(game)
            if automatic_move is not None:
                replace = True
            for player in game.players:
                if player.kind is PlayerKind.BOT:
                    await upsert_user(
                        connection,
                        PlayerIdentity(
                            player.player_id,
                            bot_display_name(player.player_id, numbered=True),
                        ),
                    )
            notices = project_events(game.drain_events())
            if automatic_move is not None:
                notices.insert(0, automatic_move)
            record.engine_data = game.serialize()
            record.lifecycle = self._lifecycle(game.phase)
            record.revision += 1
            record.updated_at = time()
            panel.view = self._next_view(
                panel.view, game, previous_phase, previous_player
            )
            panel.desired_revision += 1
            await save_game(connection, record)
            await sync_game_players(connection, record.game_id, game)
            await save_panel(connection, panel)
            await add_outbox(connection, record.game_id, chat_id, notices)
            return ActionOutcome(
                True,
                record.game_id,
                record.revision,
                True,
                replace=replace,
            )

    async def join(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        *,
        kind: PlayerKind = PlayerKind.HUMAN,
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.join(identity.user_id, kind),
            game_id,
            revision,
            replace=True,
        )

    @staticmethod
    def _require_lobby_manager(game: YatzyGame, player_id: int) -> None:
        player = game.player_map.get(player_id)
        if player is None:
            raise GameError(ErrorCode.NOT_IN_GAME, player_id=player_id)
        if not player.active:
            raise GameError(ErrorCode.PLAYER_NOT_ACTIVE, player_id=player_id)
        if player_id == game.owner_id:
            return
        remaining = game.timeout - (time() - game.last_activity)
        if remaining > 0:
            raise GameError(
                ErrorCode.OWNER_ONLY, seconds=max(1, math.ceil(remaining))
            )

    async def add_bot(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        difficulty: Difficulty | int,
    ) -> ActionOutcome:
        def operation(game: YatzyGame, panel: PanelRecord) -> None:
            self._require_lobby_manager(game, identity.user_id)
            if game.phase is not Phase.LOBBY:
                raise GameError(
                    ErrorCode.WRONG_STATE,
                    expected=Phase.LOBBY.value,
                    actual=game.phase.value,
                )
            try:
                level = Difficulty(difficulty)
            except ValueError as error:
                raise ServiceError("unknown_action") from error
            if level not in ACTIVE_DIFFICULTIES:
                raise ServiceError("unknown_action")
            bots = [player for player in game.players if player.kind is PlayerKind.BOT]
            if len(bots) >= self.max_bots:
                raise ServiceError("bot_limit", limit=self.max_bots)
            number = max((bot_number(player.player_id) or 0 for player in bots), default=0) + 1
            if number >= 1000:
                raise ServiceError("bot_limit", limit=999)
            game.join(bot_player_id(level, number), PlayerKind.BOT)

        return await self._execute(
            chat_id, identity, operation, game_id, revision, replace=True
        )

    async def remove_bot(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
    ) -> ActionOutcome:
        def operation(game: YatzyGame, panel: PanelRecord) -> None:
            self._require_lobby_manager(game, identity.user_id)
            if game.phase is not Phase.LOBBY:
                raise GameError(
                    ErrorCode.WRONG_STATE,
                    expected=Phase.LOBBY.value,
                    actual=game.phase.value,
                )
            bots = [player for player in game.players if player.kind is PlayerKind.BOT]
            if not bots:
                raise ServiceError("no_bots")
            game.leave(bots[-1].player_id, initiator_id=identity.user_id)

        return await self._execute(
            chat_id, identity, operation, game_id, revision, replace=True
        )

    async def start(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.start(identity.user_id),
            game_id,
            revision,
            replace=True,
        )

    async def roll(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        dice: Sequence[int] | None = None,
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.roll(identity.user_id, dice),
            game_id,
            revision,
        )

    async def toggle_die(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        index: int,
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.toggle_die(identity.user_id, index),
            game_id,
            revision,
        )

    async def select_all(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.select_all(identity.user_id),
            game_id,
            revision,
        )

    async def clear_selection(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.clear_selection(identity.user_id),
            game_id,
            revision,
        )

    async def reroll(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.reroll(identity.user_id),
            game_id,
            revision,
        )

    async def score(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        revision: int,
        category: Category | str,
    ) -> ActionOutcome:
        return await self._execute(
            chat_id,
            identity,
            lambda game, panel: game.score(identity.user_id, category),
            game_id,
            revision,
            replace=True,
        )

    async def confirm(
        self, chat_id: int, identity: PlayerIdentity, game_id: int, revision: int
    ) -> ActionOutcome:
        def operation(game: YatzyGame, panel: PanelRecord) -> None:
            action = panel.view.confirm_action
            target = panel.view.confirm_target
            if action == "leave":
                game.leave(identity.user_id)
            elif action == "cancel":
                game.cancel(identity.user_id)
            elif action == "kick" and target is not None:
                game.kick(identity.user_id, int(target))
            elif action == "score" and target is not None:
                game.score(identity.user_id, target)
            else:
                raise GameError(ErrorCode.UNKNOWN_ACTION)

        return await self._execute(
            chat_id,
            identity,
            operation,
            game_id,
            revision,
            replace=True,
        )

    async def navigate(
        self,
        chat_id: int,
        identity: PlayerIdentity,
        game_id: int,
        action: str,
        value: str = "",
    ) -> ActionOutcome:
        async with self._lock(chat_id), self.database.transaction() as connection:
            await upsert_user(connection, identity)
            record = await get_game(connection, game_id)
            if record is None or record.chat_id != chat_id:
                return ActionOutcome(False, game_id, errors=[Notice("no_game")])
            panel = await get_panel(connection, game_id)
            if panel is None:
                raise RuntimeError(f"Game {game_id} has no panel")
            game = self._game(record)
            try:
                error = self._apply_navigation(game, panel.view, action, value)
            except (ValueError, TypeError):
                error = Notice("unknown_action")
            if error is not None:
                return ActionOutcome(
                    False, record.game_id, record.revision, errors=[error]
                )
            panel.desired_revision += 1
            await save_panel(connection, panel)
            return ActionOutcome(
                True,
                record.game_id,
                record.revision,
                True,
                replace=action == "refresh",
            )

    @staticmethod
    def _apply_navigation(
        game: YatzyGame, view: UiState, action: str, value: str
    ) -> Notice | None:
        if action == "game":
            view.screen = Screen.GAME
            view.return_screen = None
        elif action == "scores":
            view.screen = Screen.SCORES
            view.page = 0
            view.return_screen = None
        elif action == "scorecard":
            player_id = int(value)
            if player_id not in game.player_map:
                return Notice("not_in_game", {"player_id": player_id})
            view.player_id = player_id
            view.screen = Screen.SCORECARD
        elif action == "scoring":
            if game.phase is not Phase.AWAITING_ACTION:
                return Notice("wrong_state")
            view.screen = Screen.SCORING
            view.page = 0
        elif action == "page":
            view.page = max(0, int(value))
        elif action == "help":
            view.return_screen = view.screen if view.screen is not Screen.HELP else None
            view.screen = Screen.HELP
            view.page = int(value or 0)
        elif action == "help_page":
            if view.screen is not Screen.HELP:
                return Notice("wrong_state")
            view.page = max(0, int(value))
        elif action == "back":
            back_target = view.return_screen or Screen.GAME
            view.screen = back_target
            view.return_screen = None
            view.confirm_action = None
            view.confirm_target = None
            if back_target is Screen.SCORING and game.phase is not Phase.AWAITING_ACTION:
                view.screen = Screen.GAME
        elif action == "confirm":
            confirm_action, separator, target = value.partition(".")
            if confirm_action not in ("leave", "cancel", "kick", "score"):
                return Notice("unknown_action")
            if confirm_action in ("kick", "score") and not separator:
                return Notice("unknown_action")
            if confirm_action == "kick" and int(target) not in game.player_map:
                return Notice("not_in_game", {"player_id": int(target)})
            if confirm_action == "score":
                Category(target)
            view.return_screen = view.screen
            view.confirm_action = confirm_action
            view.confirm_target = target if separator else None
            view.screen = Screen.CONFIRM
        elif action == "confirm_cancel":
            view.screen = view.return_screen or Screen.GAME
            view.return_screen = None
            view.confirm_action = None
            view.confirm_target = None
        elif action == "refresh":
            pass
        else:
            return Notice("unknown_action")
        return None

    async def set_chat_language(
        self, chat_id: int, language_code: str, game_id: int = 0
    ) -> int | None:
        locale = normalize_locale(language_code)
        async with self._lock(chat_id), self.database.transaction() as connection:
            await set_language(connection, chat_id, locale)
            record = (
                await get_game(connection, game_id)
                if game_id
                else await get_active_game(connection, chat_id)
            )
            if record is not None and record.chat_id == chat_id:
                panel = await get_panel(connection, record.game_id)
                if panel is not None:
                    panel.desired_revision += 1
                    await save_panel(connection, panel)
                return record.game_id
            return None

    async def apply_bot_action(
        self, game_id: int, revision: int, action: Action
    ) -> ActionOutcome:
        snapshot = await self.snapshot(game_id)
        if snapshot is None:
            return ActionOutcome(False, game_id, errors=[Notice("no_game")])
        game = snapshot.game
        player = game.current_player
        if not game.phase.active or player.kind is not PlayerKind.BOT:
            return ActionOutcome(
                False, game_id, snapshot.record.revision, errors=[Notice("unknown_action")]
            )
        identity = PlayerIdentity(
            player.player_id,
            bot_display_name(player.player_id, numbered=True),
        )
        return await self._execute(
            snapshot.record.chat_id,
            identity,
            lambda current, panel: apply_action(current, action),
            game_id,
            revision,
            replace=isinstance(action, ScoreAction),
        )

    async def active_bot_game_ids(self) -> list[int]:
        records = await list_active_games(self.database.connection)
        result = []
        for record in records:
            game = self._game(record)
            if game.phase.active and game.current_player.kind is PlayerKind.BOT:
                result.append(record.game_id)
        return result
