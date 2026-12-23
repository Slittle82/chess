"""Swiss-system pairing engine and standings calculator.

Pure Python, no third-party dependencies. All functions operate on plain
data structures so the engine is fully unit-testable without a database.

Game results are represented as a list of dicts:
    {"round": int, "white": player_id, "black": player_id | None,
     "result": "1-0" | "0-1" | "1/2-1/2" | "BYE" | "HALF_BYE" | None}
A bye is stored with black=None and result="BYE" (1 point, allocated by the
pairing). A half-point bye — given to a late entry for each round played
before they joined — is stored the same way with result="HALF_BYE".
result=None means the game has not been decided yet.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

WHITE_WIN = "1-0"
BLACK_WIN = "0-1"
DRAW = "1/2-1/2"
BYE = "BYE"
HALF_BYE = "HALF_BYE"
VALID_RESULTS = (WHITE_WIN, BLACK_WIN, DRAW)

# Player participation status. Only ACTIVE players are paired; PAUSED players
# sit out (no game, no points) until resumed; WITHDRAWN players have left the
# event. Everyone keeps their results, so tie-breaks stay correct.
ACTIVE = "active"
PAUSED = "paused"
WITHDRAWN = "withdrawn"
STATUSES = (ACTIVE, PAUSED, WITHDRAWN)

# Safety valve for the backtracking search: beyond this many visited nodes
# the strict no-rematch search is abandoned in favour of the relaxed pass.
_MAX_SEARCH_NODES = 500_000


@dataclass
class PlayerState:
    """Accumulated tournament state for one player, derived from results."""

    id: int
    name: str
    seed: int  # registration order, used as the final deterministic tiebreak
    team: str = ""
    status: str = ACTIVE
    score: float = 0.0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    byes: int = 0       # full-point pairing byes
    half_byes: int = 0  # half-point byes for rounds missed by a late entry
    opponents: list[int] = field(default_factory=list)
    # Per-game color history in order played, "W" or "B" (byes excluded).
    colors: list[str] = field(default_factory=list)
    # (opponent_id, points_earned) per played game, for Sonneborn-Berger.
    games: list[tuple[int, float]] = field(default_factory=list)

    @property
    def color_diff(self) -> int:
        """Whites minus blacks. Positive = has had more whites."""
        return self.colors.count("W") - self.colors.count("B")

    def last_two_same(self, color: str) -> bool:
        """True if the player's last two games were both `color`."""
        return len(self.colors) >= 2 and self.colors[-1] == self.colors[-2] == color


def build_player_states(players: list[dict], results: list[dict]) -> dict[int, PlayerState]:
    """Compute every player's state from the raw game list.

    `players` is a list of {"id": int, "name": str, "team"?, "status"?} in
    registration order. Undecided games (result=None) are ignored.
    """
    states = {
        p["id"]: PlayerState(id=p["id"], name=p["name"], seed=i,
                             team=p.get("team", ""),
                             status=p.get("status") or ACTIVE)
        for i, p in enumerate(players)
    }
    for game in sorted(results, key=lambda g: g["round"]):
        result = game.get("result")
        if result is None:
            continue
        white = states[game["white"]]
        if result == HALF_BYE:
            white.half_byes += 1
            white.score += 0.5
            continue
        if result == BYE:
            white.byes += 1
            white.score += 1.0
            continue
        black = states[game["black"]]
        white.opponents.append(black.id)
        black.opponents.append(white.id)
        white.colors.append("W")
        black.colors.append("B")
        if result == WHITE_WIN:
            white.score += 1.0
            white.wins += 1
            black.losses += 1
            white.games.append((black.id, 1.0))
            black.games.append((white.id, 0.0))
        elif result == BLACK_WIN:
            black.score += 1.0
            black.wins += 1
            white.losses += 1
            black.games.append((white.id, 1.0))
            white.games.append((black.id, 0.0))
        elif result == DRAW:
            white.score += 0.5
            black.score += 0.5
            white.draws += 1
            black.draws += 1
            white.games.append((black.id, 0.5))
            black.games.append((white.id, 0.5))
        else:
            raise ValueError(f"Unknown result: {result!r}")
    return states


# ---------------------------------------------------------------------------
# Pairing
# ---------------------------------------------------------------------------

@dataclass
class RoundPairing:
    """Output of the pairing algorithm for one round."""

    # (white_id, black_id) ordered by board: index 0 = board 1.
    boards: list[tuple[int, int]]
    bye: int | None
    warnings: list[str] = field(default_factory=list)


def pair_round(
    states: dict[int, PlayerState],
    rng: random.Random | None = None,
) -> RoundPairing:
    """Generate Swiss pairings for the next round.

    Round 1 (nobody has played a game) is paired fully at random per the
    tournament rules; later rounds use score groups with no-rematch
    backtracking, color balancing, and standard bye selection.

    Only ACTIVE players are paired; paused and withdrawn players sit the
    round out (their past games still count towards everyone's tie-breaks).
    """
    rng = rng or random.Random()
    players = [p for p in states.values() if p.status == ACTIVE]
    if len(players) < 2:
        raise ValueError("At least two active players are required to pair a round")

    warnings: list[str] = []
    first_round = all(not p.opponents and not p.byes for p in players)

    bye_player: PlayerState | None = None
    if len(players) % 2 == 1:
        bye_player, bye_warning = _select_bye(players, rng, first_round)
        if bye_warning:
            warnings.append(bye_warning)
        players = [p for p in players if p.id != bye_player.id]

    if first_round:
        rng.shuffle(players)
        pairs = [(players[i], players[i + 1]) for i in range(0, len(players), 2)]
        boards = [_assign_colors_random(a, b, rng) for a, b in pairs]
        rng.shuffle(boards)
        return RoundPairing(boards=boards, bye=bye_player.id if bye_player else None,
                            warnings=warnings)

    ordered = _ranking_order(players)
    pairs = _pair_no_rematch(ordered)
    if pairs is None:
        warnings.append(
            "No pairing without rematches was possible this round; "
            "some players meet for a second time."
        )
        pairs = _pair_allow_rematch(ordered)

    colored = [_assign_colors(a, b, rng) for a, b in pairs]
    boards = _order_boards(colored, states)
    return RoundPairing(boards=boards, bye=bye_player.id if bye_player else None,
                        warnings=warnings)


def _ranking_order(players: list[PlayerState]) -> list[PlayerState]:
    """Score descending, then seed — the order used for pairing priority."""
    return sorted(players, key=lambda p: (-p.score, p.seed))


def _select_bye(
    players: list[PlayerState], rng: random.Random, first_round: bool
) -> tuple[PlayerState, str | None]:
    """Pick the bye recipient.

    Round 1: random among everyone. Later: the lowest-ranked player in the
    lowest score group who has not yet had a bye. A second bye is only
    allowed when every player has already had one.
    """
    no_bye_yet = [p for p in players if p.byes == 0]
    warning = None
    pool = no_bye_yet
    if not pool:
        pool = players
        warning = ("Every player has already received a bye; a second bye "
                   "was unavoidable.")
    if first_round:
        return rng.choice(pool), warning
    # Lowest score group, lowest rank = last in ranking order.
    ordered = _ranking_order(pool)
    return ordered[-1], warning


def _pair_no_rematch(
    ordered: list[PlayerState],
) -> list[tuple[PlayerState, PlayerState]] | None:
    """Backtracking search for a perfect matching with no repeat opponents.

    Players are taken in ranking order; candidates for each player are
    tried closest-in-score first, which yields standard Swiss score-group
    behaviour (top of group vs next available, odd players float down).
    """
    nodes = {"visited": 0}

    def search(remaining: list[PlayerState]) -> list[tuple[PlayerState, PlayerState]] | None:
        if not remaining:
            return []
        nodes["visited"] += 1
        if nodes["visited"] > _MAX_SEARCH_NODES:
            return None
        first, rest = remaining[0], remaining[1:]
        candidates = sorted(
            (p for p in rest if p.id not in first.opponents),
            key=lambda p: (abs(p.score - first.score), p.seed),
        )
        for cand in candidates:
            sub = search([p for p in rest if p.id != cand.id])
            if sub is not None:
                return [(first, cand)] + sub
        return None

    return search(ordered)


def _pair_allow_rematch(
    ordered: list[PlayerState],
) -> list[tuple[PlayerState, PlayerState]]:
    """Fallback: greedy pairing that minimises (rematch, score distance)."""
    remaining = list(ordered)
    pairs = []
    while remaining:
        first = remaining.pop(0)
        cand = min(
            remaining,
            key=lambda p: (p.id in first.opponents, abs(p.score - first.score), p.seed),
        )
        remaining.remove(cand)
        pairs.append((first, cand))
    return pairs


def _assign_colors_random(
    a: PlayerState, b: PlayerState, rng: random.Random
) -> tuple[int, int]:
    return (a.id, b.id) if rng.random() < 0.5 else (b.id, a.id)


def _assign_colors(
    a: PlayerState, b: PlayerState, rng: random.Random
) -> tuple[int, int]:
    """Return (white_id, black_id) balancing color history.

    Priority: avoid a third consecutive identical color, then equalise
    each player's white/black difference, then alternate from the last
    color played; ties resolve randomly.
    """
    # Hard preference: a player due to avoid three of the same color in a row.
    a_needs_white, a_needs_black = a.last_two_same("B"), a.last_two_same("W")
    b_needs_white, b_needs_black = b.last_two_same("B"), b.last_two_same("W")
    if a_needs_white and not b_needs_white:
        return (a.id, b.id)
    if b_needs_white and not a_needs_white:
        return (b.id, a.id)
    if a_needs_black and not b_needs_black:
        return (b.id, a.id)
    if b_needs_black and not a_needs_black:
        return (a.id, b.id)
    # Balance overall color difference: fewer whites → gets white.
    if a.color_diff != b.color_diff:
        return (a.id, b.id) if a.color_diff < b.color_diff else (b.id, a.id)
    # Alternate from last game.
    a_last = a.colors[-1] if a.colors else None
    b_last = b.colors[-1] if b.colors else None
    if a_last != b_last:
        if a_last == "B" or b_last == "W":
            return (a.id, b.id)
        return (b.id, a.id)
    return _assign_colors_random(a, b, rng)


def _order_boards(
    colored: list[tuple[int, int]], states: dict[int, PlayerState]
) -> list[tuple[int, int]]:
    """Board 1 = strongest pairing: highest top score, then combined score."""
    def key(pair: tuple[int, int]):
        w, b = states[pair[0]], states[pair[1]]
        return (
            -max(w.score, b.score),
            -(w.score + b.score),
            min(w.seed, b.seed),
        )
    return sorted(colored, key=key)


# ---------------------------------------------------------------------------
# Standings and tie-breaks
# ---------------------------------------------------------------------------

def compute_standings(players: list[dict], results: list[dict]) -> list[dict]:
    """Full standings with tie-breaks, ranked per the tournament rules:

    points desc → Buchholz desc → Sonneborn-Berger desc → wins desc →
    name (alphabetical).
    """
    states = build_player_states(players, results)

    buchholz = {
        pid: sum(states[opp].score for opp in st.opponents)
        for pid, st in states.items()
    }
    sonneborn = {
        pid: sum(states[opp].score * pts for opp, pts in st.games)
        for pid, st in states.items()
    }

    rows = [
        {
            "id": st.id,
            "player": st.name,
            "team": st.team,
            "status": st.status,
            "points": st.score,
            "wins": st.wins,
            "draws": st.draws,
            "losses": st.losses,
            "byes": st.byes + st.half_byes,
            "half_byes": st.half_byes,
            "buchholz": round(buchholz[st.id], 2),
            "sonneborn_berger": round(sonneborn[st.id], 2),
        }
        for st in states.values()
    ]
    rows.sort(key=lambda r: (
        -r["points"], -r["buchholz"], -r["sonneborn_berger"], -r["wins"],
        r["player"].lower(),
    ))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    return rows


def add_rank_movement(standings: list[dict], players: list[dict],
                      results: list[dict]) -> list[dict]:
    """Annotate each standings row with `movement` versus the previous round.

    `movement` is the number of places gained (positive = moved up, negative =
    dropped) compared to the standings as they stood before the most recent
    round with any results. It is None when there is no earlier round to
    compare against (e.g. during/after round 1).
    """
    rounds_with_results = {g["round"] for g in results if g.get("result")}
    if len(rounds_with_results) < 2:
        for row in standings:
            row["movement"] = None
        return standings
    last = max(rounds_with_results)
    prior = [g for g in results if g["round"] < last]
    prev_rank = {row["id"]: row["rank"] for row in compute_standings(players, prior)}
    for row in standings:
        before = prev_rank.get(row["id"])
        row["movement"] = (before - row["rank"]) if before is not None else None
    return standings
