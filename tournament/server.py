"""Localhost HTTP server: static UI + JSON API. Standard library only.

The server binds to 127.0.0.1 exclusively — nothing is ever exposed to a
network — and the whole application works with no internet connection.
"""

from __future__ import annotations

import json
import random
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from . import swiss
from .db import TournamentDB
from . import exports

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

MAX_PLAYERS = 500
MIN_PLAYERS = 2
MAX_ROUNDS = 20

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _clean(text) -> str:
    """Trim and collapse internal whitespace in a user-entered name."""
    return re.sub(r"\s+", " ", (text or "").strip())


def _validate_setup(name: str, num_rounds, players: list) -> tuple[str, int, list[dict]]:
    name = (name or "").strip()
    if not name:
        raise ApiError("Tournament name is required.")
    try:
        num_rounds = int(num_rounds)
    except (TypeError, ValueError):
        raise ApiError("Number of rounds must be a whole number.")
    # Each entry may be a plain name string or a {"name", "team"} object.
    cleaned: list[dict] = []
    for item in players:
        if isinstance(item, dict):
            nm, tm = _clean(item.get("name")), _clean(item.get("team"))
        else:
            nm, tm = _clean(item), ""
        if nm:
            cleaned.append({"name": nm, "team": tm})
    if len(cleaned) < MIN_PLAYERS:
        raise ApiError(f"At least {MIN_PLAYERS} players are required.")
    if len(cleaned) > MAX_PLAYERS:
        raise ApiError(f"No more than {MAX_PLAYERS} players are supported.")
    lowered = [p["name"].lower() for p in cleaned]
    dupes = {p for p in lowered if lowered.count(p) > 1}
    if dupes:
        raise ApiError("Duplicate player names: " + ", ".join(sorted(dupes)))
    # With an odd field one player sits out each round, so the limit on
    # rematch-free rounds is the field size; with an even field it is N-1.
    max_rounds = min(MAX_ROUNDS,
                     len(cleaned) if len(cleaned) % 2 else len(cleaned) - 1)
    if not 1 <= num_rounds <= max_rounds:
        raise ApiError(
            f"Rounds must be between 1 and {max_rounds} for {len(cleaned)} players."
        )
    return name, num_rounds, cleaned


class TournamentHandler(BaseHTTPRequestHandler):
    db: TournamentDB  # injected by make_server
    protocol_version = "HTTP/1.1"

    # -- plumbing -------------------------------------------------------------

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _send(self, status: int, body: bytes, ctype: str,
              download: str | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition",
                             f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status: int = 200):
        self._send(status, json.dumps(data).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_raw_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _body(self) -> dict:
        if not self._raw_body:
            return {}
        try:
            return json.loads(self._raw_body)
        except json.JSONDecodeError:
            raise ApiError("Request body is not valid JSON.")

    # -- HTTP entry points ------------------------------------------------------

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_DELETE(self):
        self._route("DELETE")

    def _route(self, method: str):
        url = urlparse(self.path)
        # Always drain the request body, even for endpoints that ignore it:
        # with HTTP/1.1 keep-alive, unread bytes would otherwise be parsed as
        # the start of the next request on the same connection.
        self._raw_body = self._read_raw_body()
        try:
            if url.path.startswith("/api/"):
                self._api(method, url.path, parse_qs(url.query))
            elif method == "GET":
                self._static(url.path)
            else:
                self._json({"error": "Not found"}, 404)
        except ApiError as exc:
            self._json({"error": str(exc)}, exc.status)
        except BrokenPipeError:
            pass
        except Exception as exc:  # surface unexpected errors to the UI
            self._json({"error": f"Internal error: {exc}"}, 500)

    def _static(self, path: str):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if not target.is_file() or STATIC_DIR not in target.parents:
            self._json({"error": "Not found"}, 404)
            return
        ctype = _MIME.get(target.suffix.lower(), "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)

    # -- API routing ------------------------------------------------------------

    def _api(self, method: str, path: str, query: dict):
        route = (method, path)
        if route == ("GET", "/api/state"):
            return self._json(self._state())
        if route == ("POST", "/api/tournament"):
            return self._create_tournament()
        if route == ("DELETE", "/api/tournament"):
            self.db.delete_tournament()
            return self._json({"ok": True})
        if route == ("POST", "/api/sample"):
            return self._load_sample()
        if route == ("POST", "/api/rounds/next"):
            return self._next_round()
        if route == ("POST", "/api/result"):
            return self._set_result()
        if route == ("POST", "/api/rounds/truncate"):
            return self._truncate_rounds()
        if route == ("POST", "/api/players"):
            return self._add_player()
        if route == ("POST", "/api/players/update"):
            return self._update_player()
        if route == ("POST", "/api/players/status"):
            return self._set_player_status()
        if route == ("POST", "/api/players/delete"):
            return self._delete_player()
        if method == "GET" and path.startswith("/api/export/"):
            return self._export(path.removeprefix("/api/export/"), query)
        raise ApiError("Not found", 404)

    # -- state -------------------------------------------------------------------

    def _state(self) -> dict:
        t = self.db.get_tournament()
        if not t:
            return {"tournament": None}
        players = self.db.get_players()
        rounds = self.db.get_rounds()
        games = self.db.get_games()
        current = self.db.current_round()
        standings = swiss.compute_standings(players, games)
        swiss.add_rank_movement(standings, players, games)
        return {
            "tournament": {"name": t["name"], "num_rounds": t["num_rounds"],
                           "created_at": t["created_at"]},
            "players": players,
            "rounds": rounds,
            "current_round": current,
            "current_complete": self.db.round_complete(current) if current else False,
            "games": games,
            "standings": standings,
        }

    def _create_tournament(self):
        if self.db.has_tournament():
            raise ApiError("A tournament already exists. Delete it first "
                           "(Setup page) to start a new one.", 409)
        body = self._body()
        name, num_rounds, players = _validate_setup(
            body.get("name"), body.get("rounds"), body.get("players") or [])
        self.db.create_tournament(name, num_rounds, players)
        self._json(self._state())

    def _load_sample(self):
        if self.db.has_tournament():
            raise ApiError("Delete the current tournament before loading "
                           "the sample.", 409)
        from .sample import load_sample
        load_sample(self.db)
        self._json(self._state())

    def _next_round(self):
        t = self.db.get_tournament()
        if not t:
            raise ApiError("No tournament exists yet.")
        current = self.db.current_round()
        if current >= t["num_rounds"]:
            raise ApiError("All rounds have already been generated.")
        if current and not self.db.round_complete(current):
            raise ApiError(f"Enter all results for round {current} before "
                           "generating the next round.")
        players = self.db.get_players()
        active = sum(1 for p in players if p["status"] == swiss.ACTIVE)
        if active < MIN_PLAYERS:
            raise ApiError(f"At least {MIN_PLAYERS} active players are needed to "
                           "pair a round. Resume or add players first.")
        if current:
            self.db.finalize_round(current)
        states = swiss.build_player_states(players, self.db.get_games())
        pairing = swiss.pair_round(states)
        self.db.save_round(current + 1, pairing.boards, pairing.bye)
        state = self._state()
        state["warnings"] = pairing.warnings
        self._json(state)

    def _set_result(self):
        body = self._body()
        game_id = body.get("game_id")
        result = body.get("result")
        if result is not None and result not in swiss.VALID_RESULTS:
            raise ApiError("Result must be 1-0, 0-1 or 1/2-1/2.")
        games = {g["id"]: g for g in self.db.get_games()}
        game = games.get(game_id)
        if not game:
            raise ApiError("Unknown game.", 404)
        if game["black"] is None:
            raise ApiError("A bye result cannot be changed.")
        self.db.set_result(game_id, result)
        state = self._state()
        # Editing a past round invalidates later pairings; the UI offers
        # regeneration via /api/rounds/truncate.
        if game["round"] < self.db.current_round():
            state["warnings"] = [
                f"Round {game['round']} was edited. Standings are "
                "recalculated automatically, but rounds after "
                f"{game['round']} were paired using the old results."
            ]
        self._json(state)

    def _truncate_rounds(self):
        body = self._body()
        try:
            after = int(body.get("after"))
        except (TypeError, ValueError):
            raise ApiError("'after' must be a round number.")
        if after < 1 or after > self.db.current_round():
            raise ApiError("Invalid round number.")
        self.db.delete_rounds_after(after)
        self._json(self._state())

    # -- players (editable at any time) -------------------------------------------

    def _player_from_body(self, body: dict) -> dict:
        if not self.db.has_tournament():
            raise ApiError("No tournament exists yet.")
        try:
            pid = int(body.get("id"))
        except (TypeError, ValueError):
            raise ApiError("Unknown player.", 404)
        player = next((p for p in self.db.get_players() if p["id"] == pid), None)
        if not player:
            raise ApiError("Unknown player.", 404)
        return player

    def _check_name(self, name: str, exclude_id: int | None = None) -> None:
        if not name:
            raise ApiError("Player name is required.")
        for p in self.db.get_players():
            if p["id"] != exclude_id and p["name"].lower() == name.lower():
                raise ApiError(f"A player called '{p['name']}' is already registered.")

    def _add_player(self):
        if not self.db.has_tournament():
            raise ApiError("No tournament exists yet.")
        body = self._body()
        name, team = _clean(body.get("name")), _clean(body.get("team"))
        self._check_name(name)
        if len(self.db.get_players()) >= MAX_PLAYERS:
            raise ApiError(f"No more than {MAX_PLAYERS} players are supported.")
        # A late entry gets a half-point bye for every round already paired,
        # unless the request opts out with "half_point_byes": false.
        missed = (list(range(1, self.db.current_round() + 1))
                  if body.get("half_point_byes", True) else [])
        self.db.add_player(name, team, half_bye_rounds=missed)
        self._json(self._state())

    def _update_player(self):
        body = self._body()
        player = self._player_from_body(body)
        name, team = _clean(body.get("name")), _clean(body.get("team"))
        self._check_name(name, exclude_id=player["id"])
        self.db.update_player(player["id"], name, team)
        self._json(self._state())

    def _set_player_status(self):
        body = self._body()
        player = self._player_from_body(body)
        status = body.get("status")
        if status not in swiss.STATUSES:
            raise ApiError("Status must be active, paused or withdrawn.")
        self.db.set_player_status(player["id"], status)
        self._json(self._state())

    def _delete_player(self):
        body = self._body()
        player = self._player_from_body(body)
        if self.db.player_has_games(player["id"]):
            raise ApiError(f"{player['name']} has already been paired, so cannot be "
                           "removed. Mark them as withdrawn instead.")
        self.db.delete_player(player["id"])
        self._json(self._state())

    # -- exports -----------------------------------------------------------------

    def _export(self, kind: str, query: dict):
        t = self.db.get_tournament()
        if not t:
            raise ApiError("No tournament to export.")
        players = self.db.get_players()
        names = {p["id"]: p["name"] for p in players}
        games = self.db.get_games()
        standings = swiss.compute_standings(players, games)
        safe = re.sub(r"[^\w\- ]", "", t["name"]).strip().replace(" ", "_") or "tournament"
        current = self.db.current_round()

        if kind == "standings.csv":
            return self._send(200, exports.standings_csv(standings),
                              "text/csv", f"{safe}_standings.csv")
        if kind == "standings.xlsx":
            return self._send(
                200, exports.standings_xlsx(standings),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                f"{safe}_standings.xlsx")
        if kind == "standings.pdf":
            sub = f"After round {current}" if current else "No rounds played"
            return self._send(200, exports.standings_pdf(t["name"], sub, standings),
                              "application/pdf", f"{safe}_standings.pdf")

        if kind in ("pairings.csv", "pairings.pdf"):
            round_no = int(query.get("round", [current or 1])[0])
            round_games = self.db.get_games(round_no)
            if not round_games:
                raise ApiError(f"Round {round_no} has no pairings.")
            if kind == "pairings.csv":
                return self._send(200, exports.pairings_csv(round_games, names),
                                  "text/csv", f"{safe}_round{round_no}_pairings.csv")
            return self._send(200,
                              exports.pairings_pdf(t["name"], round_no, round_games, names),
                              "application/pdf", f"{safe}_round{round_no}_pairings.pdf")

        if kind == "tournament.zip":
            rounds = self.db.get_rounds()
            games_by_round = {r["number"]: self.db.get_games(r["number"])
                              for r in rounds}
            blob = exports.tournament_zip(t, players, rounds, games_by_round, standings)
            return self._send(200, blob, "application/zip", f"{safe}_complete.zip")

        raise ApiError("Unknown export.", 404)


def make_server(db_path=None, port: int = 0) -> ThreadingHTTPServer:
    """Create the server bound to localhost. port=0 picks a free port."""
    handler = type("BoundHandler", (TournamentHandler,), {})
    handler.db = TournamentDB(db_path) if db_path else TournamentDB()
    return ThreadingHTTPServer(("127.0.0.1", port), handler)
