"""Sample tournament for testing and demonstration.

Nine players (odd, so the bye logic is visible), five rounds, with the
first two rounds already played. Pairings and results are generated with
a fixed random seed so the sample is identical on every machine.
"""

from __future__ import annotations

import random

from . import swiss
from .db import TournamentDB

SAMPLE_NAME = "Springfield Club Championship (Sample)"
SAMPLE_PLAYERS = [
    {"name": "John Smith", "team": "Knights"},
    {"name": "Sarah Jones", "team": "Bishops"},
    {"name": "Mike Brown", "team": "Rooks"},
    {"name": "David Wilson", "team": "Knights"},
    {"name": "Emma Taylor", "team": "Bishops"},
    {"name": "James Lee", "team": "Rooks"},
    {"name": "Olivia Clark", "team": "Knights"},
    {"name": "Daniel Harris", "team": "Bishops"},
    {"name": "Sophie Walker", "team": "Rooks"},
]
SAMPLE_ROUNDS = 5
_PLAYED_ROUNDS = 2


def load_sample(db: TournamentDB) -> None:
    db.create_tournament(SAMPLE_NAME, SAMPLE_ROUNDS, SAMPLE_PLAYERS)
    rng = random.Random(2026)
    players = db.get_players()
    for round_no in range(1, _PLAYED_ROUNDS + 1):
        states = swiss.build_player_states(players, db.get_games())
        pairing = swiss.pair_round(states, rng)
        db.save_round(round_no, pairing.boards, pairing.bye)
        for game in db.get_games(round_no):
            if game["black"] is None:
                continue
            result = rng.choices(
                [swiss.WHITE_WIN, swiss.BLACK_WIN, swiss.DRAW],
                weights=[40, 35, 25],
            )[0]
            db.set_result(game["id"], result)
        db.finalize_round(round_no)
    # Generate (but leave unplayed) round 3 so results entry is ready to demo.
    states = swiss.build_player_states(players, db.get_games())
    pairing = swiss.pair_round(states, rng)
    db.save_round(_PLAYED_ROUNDS + 1, pairing.boards, pairing.bye)
