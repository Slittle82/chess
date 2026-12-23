"""SQLite persistence for a single tournament.

Every mutating function opens a connection, commits, and closes — so each
user action is durably saved the moment it happens. The database is a
single file (tournament.db) next to the application; no server required.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "tournament.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tournament (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    name        TEXT NOT NULL,
    num_rounds  INTEGER NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS players (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    name  TEXT NOT NULL UNIQUE COLLATE NOCASE,
    team  TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active'  -- 'active' | 'paused' | 'withdrawn'
);
CREATE TABLE IF NOT EXISTS games (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    round  INTEGER NOT NULL,
    board  INTEGER,                -- NULL for the bye "game"
    white  INTEGER NOT NULL REFERENCES players(id),
    black  INTEGER REFERENCES players(id),  -- NULL for a bye
    result TEXT                    -- '1-0' | '0-1' | '1/2-1/2' | 'BYE' | 'HALF_BYE' | NULL
);
CREATE TABLE IF NOT EXISTS rounds (
    number    INTEGER PRIMARY KEY,
    finalized INTEGER NOT NULL DEFAULT 0
);
"""


class TournamentDB:
    def __init__(self, path: Path | str = DEFAULT_DB_PATH):
        self.path = Path(path)
        with self._connect() as con:
            con.executescript(_SCHEMA)
            # Migrate databases created before the team column existed.
            cols = [r["name"] for r in con.execute("PRAGMA table_info(players)")]
            if "team" not in cols:
                con.execute("ALTER TABLE players ADD COLUMN team TEXT NOT NULL DEFAULT ''")
            if "status" not in cols:
                con.execute("ALTER TABLE players ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    # -- tournament lifecycle ------------------------------------------------

    def create_tournament(self, name: str, num_rounds: int, players: list) -> None:
        """Create a fresh tournament, replacing any existing one.

        `players` accepts either plain name strings or {"name", "team"} dicts.
        """
        rows = []
        for p in players:
            if isinstance(p, str):
                rows.append((p, ""))
            else:
                rows.append((p["name"], p.get("team", "")))
        with self._connect() as con:
            con.execute("DELETE FROM games")
            con.execute("DELETE FROM rounds")
            con.execute("DELETE FROM players")
            con.execute("DELETE FROM tournament")
            con.execute(
                "INSERT INTO tournament (id, name, num_rounds, created_at) VALUES (1, ?, ?, ?)",
                (name, num_rounds, datetime.now(timezone.utc).isoformat()),
            )
            con.executemany("INSERT INTO players (name, team) VALUES (?, ?)", rows)

    def has_tournament(self) -> bool:
        with self._connect() as con:
            return con.execute("SELECT 1 FROM tournament").fetchone() is not None

    def get_tournament(self) -> dict | None:
        with self._connect() as con:
            row = con.execute("SELECT * FROM tournament").fetchone()
            return dict(row) if row else None

    def delete_tournament(self) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM games")
            con.execute("DELETE FROM rounds")
            con.execute("DELETE FROM players")
            con.execute("DELETE FROM tournament")

    # -- players ---------------------------------------------------------------

    def get_players(self) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT id, name, team, status FROM players ORDER BY id").fetchall()
            return [dict(r) for r in rows]

    def add_player(self, name: str, team: str = "",
                   half_bye_rounds: list[int] | None = None) -> int:
        """Register a player (also allowed after rounds have started).

        `half_bye_rounds` lists rounds the late entry missed; each is
        recorded as a half-point bye.
        """
        with self._connect() as con:
            cur = con.execute("INSERT INTO players (name, team) VALUES (?, ?)", (name, team))
            pid = cur.lastrowid
            con.executemany(
                "INSERT INTO games (round, board, white, black, result) "
                "VALUES (?, NULL, ?, NULL, 'HALF_BYE')",
                [(r, pid) for r in (half_bye_rounds or [])],
            )
            return pid

    def update_player(self, player_id: int, name: str, team: str) -> bool:
        """Correct a player's name/team. Games reference ids, so history follows."""
        with self._connect() as con:
            cur = con.execute("UPDATE players SET name = ?, team = ? WHERE id = ?",
                              (name, team, player_id))
            return cur.rowcount > 0

    def set_player_status(self, player_id: int, status: str) -> bool:
        with self._connect() as con:
            cur = con.execute("UPDATE players SET status = ? WHERE id = ?",
                              (status, player_id))
            return cur.rowcount > 0

    def player_has_games(self, player_id: int) -> bool:
        with self._connect() as con:
            # Half-point byes for missed rounds don't count: the player was
            # never actually paired.
            row = con.execute(
                "SELECT 1 FROM games WHERE (white = ? OR black = ?) "
                "AND result IS NOT 'HALF_BYE' LIMIT 1",
                (player_id, player_id)).fetchone()
            return row is not None

    def delete_player(self, player_id: int) -> bool:
        """Remove a player who has never been paired (e.g. added by mistake)."""
        with self._connect() as con:
            con.execute("DELETE FROM games WHERE white = ? AND result = 'HALF_BYE'",
                        (player_id,))
            cur = con.execute("DELETE FROM players WHERE id = ?", (player_id,))
            return cur.rowcount > 0

    # -- rounds and games --------------------------------------------------------

    def save_round(self, number: int, boards: list[tuple[int, int]], bye: int | None) -> None:
        """Persist generated pairings for a round (results initially empty)."""
        with self._connect() as con:
            con.execute("INSERT INTO rounds (number, finalized) VALUES (?, 0)", (number,))
            con.executemany(
                "INSERT INTO games (round, board, white, black, result) VALUES (?, ?, ?, ?, NULL)",
                [(number, i + 1, w, b) for i, (w, b) in enumerate(boards)],
            )
            if bye is not None:
                con.execute(
                    "INSERT INTO games (round, board, white, black, result) VALUES (?, NULL, ?, NULL, 'BYE')",
                    (number, bye),
                )

    def get_rounds(self) -> list[dict]:
        with self._connect() as con:
            rows = con.execute("SELECT number, finalized FROM rounds ORDER BY number").fetchall()
            return [dict(r) for r in rows]

    def current_round(self) -> int:
        """Highest generated round number, or 0 if none."""
        with self._connect() as con:
            row = con.execute("SELECT MAX(number) AS n FROM rounds").fetchone()
            return row["n"] or 0

    def get_games(self, round_no: int | None = None) -> list[dict]:
        sql = ("SELECT id, round, board, white, black, result FROM games "
               "ORDER BY round, board IS NULL, board")
        params: tuple = ()
        if round_no is not None:
            sql = sql.replace("FROM games", "FROM games WHERE round = ?")
            params = (round_no,)
        with self._connect() as con:
            return [dict(r) for r in con.execute(sql, params).fetchall()]

    def set_result(self, game_id: int, result: str | None) -> bool:
        """Set or clear a game result. Bye rows cannot be changed."""
        with self._connect() as con:
            cur = con.execute(
                "UPDATE games SET result = ? WHERE id = ? AND black IS NOT NULL",
                (result, game_id),
            )
            return cur.rowcount > 0

    def finalize_round(self, number: int) -> None:
        with self._connect() as con:
            con.execute("UPDATE rounds SET finalized = 1 WHERE number = ?", (number,))

    def round_complete(self, number: int) -> bool:
        """True when every non-bye game in the round has a result."""
        with self._connect() as con:
            row = con.execute(
                "SELECT COUNT(*) AS open FROM games WHERE round = ? AND result IS NULL",
                (number,),
            ).fetchone()
            return row["open"] == 0

    def delete_rounds_after(self, number: int) -> int:
        """Drop all rounds beyond `number` (used when past results change)."""
        with self._connect() as con:
            cur = con.execute("DELETE FROM games WHERE round > ?", (number,))
            con.execute("DELETE FROM rounds WHERE number > ?", (number,))
            return cur.rowcount
