from __future__ import annotations

import random
from pathlib import Path

import pytest
from libyatzy import Phase, Variant
from libyatzyai import legal_actions
from yatzybot.db import Database
from yatzybot.i18n import Localizer
from yatzybot.models import PlayerIdentity
from yatzybot.screens import PanelRenderer
from yatzybot.service import GameService

from test_screens import RULES


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("seed", "variant"),
    [
        (7, Variant.YATZY),
        (19, Variant.YAHTZEE),
        (43, Variant.MAXI_YATZY),
        (81, Variant.FORCED_MAXI_YATZY),
    ],
)
async def test_full_games_survive_restarts(
    tmp_path: Path, seed: int, variant: Variant
) -> None:
    rng = random.Random(seed)
    path = str(tmp_path / f"game-{seed}.db")
    database = Database(path)
    await database.connect()
    service = GameService(database, random_source=rng)
    chat_id = -1000 - seed
    identities = [PlayerIdentity(number, f"Player {number}") for number in range(1, 4)]
    created = await service.create_lobby(chat_id, identities[0], variant)
    assert created.ok and created.game_id is not None
    game_id = created.game_id
    revision = created.revision
    for identity in identities[1:]:
        joined = await service.join(chat_id, identity, game_id, revision)
        assert joined.ok
        revision = joined.revision
    started = await service.start(chat_id, identities[0], game_id, revision)
    assert started.ok
    revision = started.revision
    steps = 0
    scored_turns = 0
    renderer = PanelRenderer(Localizer(), RULES)
    try:
        while steps < 1000:
            snapshot = await service.snapshot(game_id)
            assert snapshot
            game = snapshot.game
            if game.phase is Phase.FINISHED:
                assert all(player.scorecard.filled for player in game.players)
                assert scored_turns == 3 * variant.round_count
                return
            current = game.current_player.player_id
            identity = identities[current - 1]
            if game.phase is Phase.AWAITING_ROLL:
                outcome = await service.roll(chat_id, identity, game_id, revision)
            else:
                assert game.phase is Phase.AWAITING_ACTION
                assert legal_actions(game)
                if game.can_reroll() and rng.random() < 0.5:
                    assert game.hand is not None
                    for index in range(len(game.hand)):
                        if rng.random() < 0.4:
                            selected = await service.toggle_die(
                                chat_id, identity, game_id, revision, index
                            )
                            assert selected.ok
                            revision = selected.revision
                    snapshot = await service.snapshot(game_id)
                    assert snapshot
                    if snapshot.game.reroll_selection:
                        outcome = await service.reroll(
                            chat_id, identity, game_id, revision
                        )
                        assert outcome.ok
                        revision = outcome.revision
                        snapshot = await service.snapshot(game_id)
                        assert snapshot
                        game = snapshot.game
                options = game.current_player.scorecard.score_options(game.hand or ())
                option = rng.choice(options)
                outcome = await service.score(
                    chat_id, identity, game_id, revision, option.category
                )
                scored_turns += 1
            assert outcome.ok, (seed, steps, outcome.errors)
            revision = outcome.revision
            steps += 1
            snapshot = await service.snapshot(game_id)
            assert snapshot
            snapshot.locale = "ru" if steps % 2 else "en"
            rendered = renderer.render(snapshot)
            assert rendered.text and len(rendered.text) <= 4096
            if steps % 11 == 0:
                await database.close()
                database = Database(path)
                await database.connect()
                service = GameService(database, random_source=rng)
        raise AssertionError(f"Game {seed} did not finish within 1000 actions")
    finally:
        await database.close()
