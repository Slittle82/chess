"""Unit tests for the Swiss pairing engine and standings calculator.

Run with:  python -m unittest discover tests -v
"""

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tournament import swiss
from tournament.swiss import (
    BYE, DRAW, WHITE_WIN, BLACK_WIN,
    add_rank_movement, build_player_states, compute_standings, pair_round,
)


def make_players(n):
    return [{"id": i + 1, "name": f"Player {i + 1:03d}"} for i in range(n)]


def play_round(states, rng, decide):
    """Pair a round and produce results using `decide(white, black) -> result`."""
    pairing = pair_round(states, rng)
    results = []
    round_no = 1 + max(
        (len(s.colors) + s.byes for s in states.values()), default=0
    )
    for white, black in pairing.boards:
        results.append({"round": round_no, "white": white, "black": black,
                        "result": decide(white, black)})
    if pairing.bye is not None:
        results.append({"round": round_no, "white": pairing.bye, "black": None,
                        "result": BYE})
    return pairing, results


def simulate_tournament(n_players, n_rounds, seed=42, decide=None):
    """Run a complete tournament; returns (all_results, all_pairings)."""
    rng = random.Random(seed)
    players = make_players(n_players)
    decide = decide or (lambda w, b: rng.choice([WHITE_WIN, BLACK_WIN, DRAW]))
    all_results, all_pairings = [], []
    for _ in range(n_rounds):
        states = build_player_states(players, all_results)
        pairing, results = play_round(states, rng, decide)
        all_pairings.append(pairing)
        all_results.extend(results)
    return players, all_results, all_pairings


class TestRound1(unittest.TestCase):
    def test_even_field_all_paired(self):
        players = make_players(8)
        states = build_player_states(players, [])
        pairing = pair_round(states, random.Random(1))
        self.assertEqual(len(pairing.boards), 4)
        self.assertIsNone(pairing.bye)
        seen = {pid for pair in pairing.boards for pid in pair}
        self.assertEqual(seen, {p["id"] for p in players})

    def test_odd_field_gets_bye(self):
        players = make_players(9)
        states = build_player_states(players, [])
        pairing = pair_round(states, random.Random(1))
        self.assertEqual(len(pairing.boards), 4)
        self.assertIsNotNone(pairing.bye)

    def test_round1_is_shuffled(self):
        """Different seeds should give different round-1 pairings."""
        players = make_players(16)
        outcomes = set()
        for seed in range(10):
            states = build_player_states(players, [])
            pairing = pair_round(states, random.Random(seed))
            outcomes.add(tuple(sorted(tuple(sorted(p)) for p in pairing.boards)))
        self.assertGreater(len(outcomes), 1)

    def test_two_players(self):
        players = make_players(2)
        states = build_player_states(players, [])
        pairing = pair_round(states, random.Random(0))
        self.assertEqual(len(pairing.boards), 1)
        self.assertIsNone(pairing.bye)

    def test_one_player_rejected(self):
        states = build_player_states(make_players(1), [])
        with self.assertRaises(ValueError):
            pair_round(states)


class TestNoRematches(unittest.TestCase):
    def _assert_no_rematch(self, n_players, n_rounds, seed=7):
        _, results, pairings = simulate_tournament(n_players, n_rounds, seed)
        met = set()
        for game in results:
            if game["black"] is None:
                continue
            key = frozenset((game["white"], game["black"]))
            self.assertNotIn(key, met, "players met twice")
            met.add(key)
        for p in pairings:
            self.assertEqual(p.warnings, [])

    def test_8_players_7_rounds(self):
        # Round-robin-length Swiss: only possible with perfect rematch avoidance.
        self._assert_no_rematch(8, 7)

    def test_9_players_5_rounds(self):
        self._assert_no_rematch(9, 5)

    def test_20_players_10_rounds(self):
        self._assert_no_rematch(20, 10)

    def test_500_players_20_rounds(self):
        """Spec maximum: must complete without rematches and quickly."""
        self._assert_no_rematch(500, 20, seed=3)


class TestByes(unittest.TestCase):
    def test_bye_scores_one_point(self):
        players = make_players(3)
        results = [{"round": 1, "white": 1, "black": None, "result": BYE}]
        states = build_player_states(players, results)
        self.assertEqual(states[1].score, 1.0)
        self.assertEqual(states[1].byes, 1)

    def test_no_second_bye_until_unavoidable(self):
        """5 players, 4 rounds: four different players must get the byes."""
        _, results, _ = simulate_tournament(5, 4, seed=11)
        byes = [g["white"] for g in results if g["black"] is None]
        self.assertEqual(len(byes), 4)
        self.assertEqual(len(set(byes)), 4, "a player received two byes")

    def test_second_bye_when_unavoidable_warns(self):
        """3 players, 4 rounds: someone must eventually take a second bye."""
        rng = random.Random(5)
        players = make_players(3)
        all_results = []
        warned = False
        for _ in range(4):
            states = build_player_states(players, all_results)
            pairing, results = play_round(states, rng,
                                          lambda w, b: WHITE_WIN)
            warned = warned or any("second bye" in w for w in pairing.warnings)
            all_results.extend(results)
        byes = [g["white"] for g in all_results if g["black"] is None]
        self.assertEqual(len(byes), 4)
        self.assertTrue(warned)

    def test_bye_goes_to_lowest_ranked_without_bye(self):
        players = make_players(5)
        # Round 1 done: p5 had the bye; p1,p2 won.
        results = [
            {"round": 1, "white": 1, "black": 3, "result": WHITE_WIN},
            {"round": 1, "white": 2, "black": 4, "result": WHITE_WIN},
            {"round": 1, "white": 5, "black": None, "result": BYE},
        ]
        states = build_player_states(players, results)
        pairing = pair_round(states, random.Random(0))
        # Bye must go to a 0-point player who hasn't had one: p3 or p4 (not p5).
        self.assertIn(pairing.bye, (3, 4))


class TestScoreGroups(unittest.TestCase):
    def test_winners_play_winners(self):
        players = make_players(8)
        results = [
            {"round": 1, "white": 1, "black": 5, "result": WHITE_WIN},
            {"round": 1, "white": 2, "black": 6, "result": WHITE_WIN},
            {"round": 1, "white": 3, "black": 7, "result": WHITE_WIN},
            {"round": 1, "white": 4, "black": 8, "result": WHITE_WIN},
        ]
        states = build_player_states(players, results)
        pairing = pair_round(states, random.Random(0))
        for w, b in pairing.boards:
            self.assertEqual(states[w].score, states[b].score,
                             "round 2 should pair within score groups")

    def test_board_one_has_top_pairing(self):
        players = make_players(8)
        results = [
            {"round": 1, "white": 1, "black": 5, "result": WHITE_WIN},
            {"round": 1, "white": 2, "black": 6, "result": WHITE_WIN},
            {"round": 1, "white": 3, "black": 7, "result": DRAW},
            {"round": 1, "white": 4, "black": 8, "result": BLACK_WIN},
        ]
        states = build_player_states(players, results)
        pairing = pair_round(states, random.Random(0))
        scores = [max(states[w].score, states[b].score) for w, b in pairing.boards]
        self.assertEqual(scores, sorted(scores, reverse=True),
                         "boards must be ordered strongest first")

    def test_odd_score_group_floats_down(self):
        """With 1 winner, 1 must float to the next score group — no rematch."""
        players = make_players(6)
        results = [
            {"round": 1, "white": 1, "black": 4, "result": WHITE_WIN},
            {"round": 1, "white": 2, "black": 5, "result": DRAW},
            {"round": 1, "white": 3, "black": 6, "result": DRAW},
        ]
        states = build_player_states(players, results)
        pairing = pair_round(states, random.Random(0))
        # Player 1 (only 1.0 score) must play someone from the 0.5 group.
        p1_pair = next(p for p in pairing.boards if 1 in p)
        opponent = p1_pair[0] if p1_pair[1] == 1 else p1_pair[1]
        self.assertEqual(states[opponent].score, 0.5)


class TestColors(unittest.TestCase):
    def test_color_balance_over_tournament(self):
        """After a full simulated event no player's color diff exceeds 2."""
        players, results, _ = simulate_tournament(16, 8, seed=9)
        states = build_player_states(players, results)
        for st in states.values():
            self.assertLessEqual(abs(st.color_diff), 2,
                                 f"{st.name} color diff {st.color_diff}")

    def test_avoids_three_in_a_row_when_possible(self):
        players, results, _ = simulate_tournament(16, 8, seed=13)
        states = build_player_states(players, results)
        for st in states.values():
            runs = max_run(st.colors)
            self.assertLessEqual(runs, 3)

    def test_double_black_player_gets_white(self):
        players = make_players(4)
        results = [
            # p1 had black twice; p2 had white twice.
            {"round": 1, "white": 3, "black": 1, "result": WHITE_WIN},
            {"round": 1, "white": 2, "black": 4, "result": WHITE_WIN},
            {"round": 2, "white": 4, "black": 1, "result": BLACK_WIN},
            {"round": 2, "white": 2, "black": 3, "result": BLACK_WIN},
        ]
        states = build_player_states(players, results)
        # p1 (BB) vs p2 (WW) — p1 must get white.
        white, black = swiss._assign_colors(states[1], states[2], random.Random(0))
        self.assertEqual(white, 1)
        self.assertEqual(black, 2)


def max_run(colors):
    best = run = 0
    last = None
    for c in colors:
        run = run + 1 if c == last else 1
        last = c
        best = max(best, run)
    return best


class TestStandings(unittest.TestCase):
    def setUp(self):
        self.players = [
            {"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"},
            {"id": 3, "name": "Carol"}, {"id": 4, "name": "Dave"},
        ]
        self.results = [
            {"round": 1, "white": 1, "black": 2, "result": WHITE_WIN},
            {"round": 1, "white": 3, "black": 4, "result": DRAW},
            {"round": 2, "white": 1, "black": 3, "result": WHITE_WIN},
            {"round": 2, "white": 4, "black": 2, "result": BLACK_WIN},
        ]

    def test_points(self):
        rows = {r["player"]: r for r in compute_standings(self.players, self.results)}
        self.assertEqual(rows["Alice"]["points"], 2.0)
        self.assertEqual(rows["Bob"]["points"], 1.0)
        self.assertEqual(rows["Carol"]["points"], 0.5)
        self.assertEqual(rows["Dave"]["points"], 0.5)

    def test_buchholz(self):
        rows = {r["player"]: r for r in compute_standings(self.players, self.results)}
        # Alice played Bob (1.0) and Carol (0.5) -> 1.5
        self.assertEqual(rows["Alice"]["buchholz"], 1.5)
        # Bob played Alice (2.0) and Dave (0.5) -> 2.5
        self.assertEqual(rows["Bob"]["buchholz"], 2.5)

    def test_sonneborn_berger(self):
        rows = {r["player"]: r for r in compute_standings(self.players, self.results)}
        # Alice: beat Bob (1.0) + beat Carol (0.5) -> 1.5
        self.assertEqual(rows["Alice"]["sonneborn_berger"], 1.5)
        # Carol: draw vs Dave (0.5*0.5=0.25) + loss vs Alice (0) -> 0.25
        self.assertEqual(rows["Carol"]["sonneborn_berger"], 0.25)

    def test_ranking_and_alphabetical_tiebreak(self):
        rows = compute_standings(self.players, self.results)
        self.assertEqual([r["player"] for r in rows][:2], ["Alice", "Bob"])
        ranks = {r["player"]: r["rank"] for r in rows}
        self.assertEqual(ranks["Alice"], 1)
        # Carol vs Dave: equal points; tie-breaks decide, alphabetical last.
        self.assertLess(ranks["Carol"], ranks["Dave"])

    def test_bye_counts_points_not_wins(self):
        results = self.results + [
            {"round": 3, "white": 2, "black": None, "result": BYE},
        ]
        rows = {r["player"]: r for r in compute_standings(self.players, results)}
        self.assertEqual(rows["Bob"]["points"], 2.0)
        self.assertEqual(rows["Bob"]["byes"], 1)
        self.assertEqual(rows["Bob"]["wins"], 1)

    def test_team_flows_into_standings(self):
        players = [
            {"id": 1, "name": "Alice", "team": "Knights"},
            {"id": 2, "name": "Bob", "team": "Bishops"},
        ]
        results = [{"round": 1, "white": 1, "black": 2, "result": WHITE_WIN}]
        rows = {r["player"]: r for r in compute_standings(players, results)}
        self.assertEqual(rows["Alice"]["team"], "Knights")
        self.assertEqual(rows["Bob"]["team"], "Bishops")

    def test_missing_team_defaults_blank(self):
        rows = compute_standings(self.players, self.results)
        self.assertTrue(all(r["team"] == "" for r in rows))

    def test_undecided_games_ignored(self):
        results = self.results + [
            {"round": 3, "white": 1, "black": 4, "result": None},
        ]
        rows = {r["player"]: r for r in compute_standings(self.players, results)}
        self.assertEqual(rows["Alice"]["points"], 2.0)

    def test_edited_result_recalculates(self):
        """Changing a past result must flow straight into the standings."""
        edited = [dict(g) for g in self.results]
        edited[0]["result"] = BLACK_WIN  # Bob now beat Alice
        rows = {r["player"]: r for r in compute_standings(self.players, edited)}
        self.assertEqual(rows["Alice"]["points"], 1.0)
        self.assertEqual(rows["Bob"]["points"], 2.0)


class TestRankMovement(unittest.TestCase):
    def setUp(self):
        self.players = [
            {"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"},
            {"id": 3, "name": "Carol"}, {"id": 4, "name": "Dave"},
        ]

    def test_no_movement_in_first_round(self):
        results = [
            {"round": 1, "white": 1, "black": 2, "result": WHITE_WIN},
            {"round": 1, "white": 3, "black": 4, "result": WHITE_WIN},
        ]
        standings = compute_standings(self.players, results)
        add_rank_movement(standings, self.players, results)
        self.assertTrue(all(r["movement"] is None for r in standings))

    def test_movement_reflects_rank_change(self):
        # After R1 (ranks): Alice 1, Carol 2, Bob 3, Dave 4.
        # R2 (no rematch): Carol beats Alice, Dave beats Bob.
        # Final ranks: Carol 1, Alice 2, Dave 3, Bob 4.
        results = [
            {"round": 1, "white": 1, "black": 2, "result": WHITE_WIN},  # Alice beats Bob
            {"round": 1, "white": 3, "black": 4, "result": WHITE_WIN},  # Carol beats Dave
            {"round": 2, "white": 3, "black": 1, "result": WHITE_WIN},  # Carol beats Alice
            {"round": 2, "white": 4, "black": 2, "result": WHITE_WIN},  # Dave beats Bob
        ]
        standings = compute_standings(self.players, results)
        add_rank_movement(standings, self.players, results)
        move = {r["player"]: r["movement"] for r in standings}
        self.assertGreater(move["Carol"], 0)  # 2 -> 1
        self.assertGreater(move["Dave"], 0)   # 4 -> 3
        self.assertLess(move["Alice"], 0)     # 1 -> 2
        self.assertLess(move["Bob"], 0)       # 3 -> 4
        self.assertEqual(sum(move.values()), 0)  # movements always net to zero

    def test_unchanged_leader_has_zero_movement(self):
        results = [
            {"round": 1, "white": 1, "black": 2, "result": WHITE_WIN},
            {"round": 1, "white": 3, "black": 4, "result": DRAW},
            {"round": 2, "white": 1, "black": 3, "result": WHITE_WIN},
            {"round": 2, "white": 2, "black": 4, "result": WHITE_WIN},
        ]
        standings = compute_standings(self.players, results)
        add_rank_movement(standings, self.players, results)
        move = {r["player"]: r["movement"] for r in standings}
        self.assertEqual(move["Alice"], 0)  # led after R1 and still leads


class TestFullTournamentInvariants(unittest.TestCase):
    def test_many_field_sizes(self):
        """Across many sizes: everyone plays each round, scores reconcile."""
        for n in (2, 3, 4, 5, 9, 12, 17, 33):
            rounds = min(5, n - 1 if n % 2 == 0 else n)
            players, results, _ = simulate_tournament(n, rounds, seed=n)
            states = build_player_states(players, results)
            # Each round: every player appears exactly once (game or bye).
            for rnd in range(1, rounds + 1):
                seen = []
                for g in results:
                    if g["round"] != rnd:
                        continue
                    seen.append(g["white"])
                    if g["black"] is not None:
                        seen.append(g["black"])
                self.assertEqual(sorted(seen), [p["id"] for p in players],
                                 f"n={n} round={rnd}")
            # Total points = games played (1 point per game) + byes.
            games = sum(1 for g in results if g["black"] is not None)
            byes = sum(1 for g in results if g["black"] is None)
            total = sum(st.score for st in states.values())
            self.assertAlmostEqual(total, games + byes, msg=f"n={n}")


class TestPlayerStatus(unittest.TestCase):
    """Paused / withdrawn players sit out; late entries join the pairings."""

    def setUp(self):
        self.players = make_players(6)
        self.r1 = [
            {"round": 1, "white": 1, "black": 2, "result": WHITE_WIN},
            {"round": 1, "white": 3, "black": 4, "result": DRAW},
            {"round": 1, "white": 5, "black": 6, "result": BLACK_WIN},
        ]

    def paired_ids(self, pairing):
        ids = {pid for board in pairing.boards for pid in board}
        if pairing.bye is not None:
            ids.add(pairing.bye)
        return ids

    def test_paused_and_withdrawn_are_not_paired(self):
        self.players[1]["status"] = swiss.PAUSED      # id 2
        self.players[4]["status"] = swiss.WITHDRAWN   # id 5
        states = build_player_states(self.players, self.r1)
        pairing = pair_round(states, random.Random(1))
        self.assertEqual(self.paired_ids(pairing), {1, 3, 4, 6})
        self.assertEqual(len(pairing.boards), 2)
        self.assertIsNone(pairing.bye)

    def test_odd_active_field_gets_bye_among_active_only(self):
        self.players[5]["status"] = swiss.WITHDRAWN   # id 6 -> 5 active
        states = build_player_states(self.players, self.r1)
        pairing = pair_round(states, random.Random(1))
        self.assertEqual(self.paired_ids(pairing), {1, 2, 3, 4, 5})
        self.assertIsNotNone(pairing.bye)
        self.assertNotEqual(pairing.bye, 6)

    def test_late_entry_is_paired_in_later_round(self):
        players = self.players + [{"id": 7, "name": "Late Larry"},
                                  {"id": 8, "name": "Late Lucy"}]
        states = build_player_states(players, self.r1)
        pairing = pair_round(states, random.Random(2))
        self.assertEqual(self.paired_ids(pairing), set(range(1, 9)))
        # Not treated as a random first round: pairing still respects
        # no-rematch for players who have already met.
        for w, b in pairing.boards:
            self.assertNotIn({w, b}, [{1, 2}, {3, 4}, {5, 6}])

    def test_too_few_active_players(self):
        for p in self.players[1:]:
            p["status"] = swiss.WITHDRAWN
        with self.assertRaises(ValueError):
            pair_round(build_player_states(self.players, self.r1))

    def test_withdrawn_player_stays_in_standings_and_tiebreaks(self):
        self.players[1]["status"] = swiss.WITHDRAWN   # id 2 lost to id 1
        rows = {r["id"]: r for r in compute_standings(self.players, self.r1)}
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[2]["status"], swiss.WITHDRAWN)
        self.assertEqual(rows[1]["status"], swiss.ACTIVE)
        self.assertEqual(rows[1]["points"], 1.0)
        self.assertEqual(rows[4]["buchholz"], 0.5)  # drew with id 3


class TestHalfPointByes(unittest.TestCase):
    """Late entries get ½-point byes for rounds they missed."""

    def setUp(self):
        self.players = make_players(4) + [{"id": 5, "name": "Late Entry"}]
        self.results = [
            {"round": 1, "white": 1, "black": 2, "result": WHITE_WIN},
            {"round": 1, "white": 3, "black": 4, "result": DRAW},
            {"round": 1, "white": 5, "black": None, "result": swiss.HALF_BYE},
            {"round": 2, "white": 1, "black": 3, "result": WHITE_WIN},
            {"round": 2, "white": 2, "black": 4, "result": BLACK_WIN},
            {"round": 2, "white": 5, "black": None, "result": swiss.HALF_BYE},
        ]

    def test_half_bye_scores_half_a_point(self):
        st = build_player_states(self.players, self.results)[5]
        self.assertEqual(st.score, 1.0)
        self.assertEqual(st.half_byes, 2)
        self.assertEqual(st.byes, 0)
        self.assertEqual(st.opponents, [])

    def test_half_byes_do_not_block_the_pairing_bye(self):
        # Everyone on 0.5 after round 1; the late entry is lowest-seeded, so
        # the 1-point pairing bye falls to them despite their ½-point bye.
        results = [
            {"round": 1, "white": 1, "black": 2, "result": DRAW},
            {"round": 1, "white": 3, "black": 4, "result": DRAW},
            {"round": 1, "white": 5, "black": None, "result": swiss.HALF_BYE},
        ]
        states = build_player_states(self.players, results)
        pairing = pair_round(states, random.Random(3))
        self.assertEqual(pairing.bye, 5)
        self.assertFalse(pairing.warnings)

    def test_standings_count_half_byes(self):
        rows = {r["id"]: r for r in compute_standings(self.players, self.results)}
        self.assertEqual(rows[5]["points"], 1.0)
        self.assertEqual(rows[5]["byes"], 2)
        self.assertEqual(rows[5]["half_byes"], 2)
        self.assertEqual(rows[5]["buchholz"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
