"""Tournament report exports: CSV, XLSX, PDF, and a complete ZIP archive.

All generators return bytes ready to stream to the browser. Nothing here
touches the network — every format is produced locally with the standard
library (see pdfgen / xlsxgen for the PDF and Excel writers).
"""

from __future__ import annotations

import csv
import io
import json
import zipfile

from .pdfgen import table_pdf
from .xlsxgen import make_xlsx

STANDINGS_HEADERS = ["Rank", "Player", "Team", "Points", "Wins", "Draws",
                     "Losses", "Byes", "Buchholz", "Sonneborn-Berger"]
PAIRING_HEADERS = ["Board", "White", "Black", "Result"]


def _fmt_pts(value: float) -> str:
    """0.5 -> '0.5', 2.0 -> '2' for compact display."""
    return str(int(value)) if value == int(value) else str(value)


def _standings_rows(standings: list[dict]) -> list[list]:
    return [
        [s["rank"], s["player"], s.get("team", ""), s["points"], s["wins"],
         s["draws"], s["losses"], s["byes"], s["buchholz"], s["sonneborn_berger"]]
        for s in standings
    ]


def _pairing_rows(games: list[dict], names: dict[int, str]) -> list[list]:
    rows = []
    for g in games:
        if g["black"] is None and g["result"] == "HALF_BYE":
            rows.append(["—", names[g["white"]], "BYE", "½ (late entry)"])
        elif g["black"] is None:
            rows.append(["—", names[g["white"]], "BYE", "1-0 (bye)"])
        else:
            rows.append([g["board"], names[g["white"]], names[g["black"]],
                         g["result"] or ""])
    return rows


def _csv_bytes(headers: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    writer.writerows(rows)
    # BOM so Excel opens UTF-8 names correctly when double-clicked.
    return ("﻿" + buf.getvalue()).encode("utf-8")


# -- standings ---------------------------------------------------------------

def standings_csv(standings: list[dict]) -> bytes:
    return _csv_bytes(STANDINGS_HEADERS, _standings_rows(standings))


def standings_xlsx(standings: list[dict]) -> bytes:
    rows = [STANDINGS_HEADERS] + _standings_rows(standings)
    return make_xlsx([("Standings", rows)])


def standings_pdf(tournament_name: str, subtitle: str, standings: list[dict]) -> bytes:
    rows = [
        [str(s["rank"]), s["player"], s.get("team", ""), _fmt_pts(s["points"]),
         str(s["wins"]), str(s["draws"]), str(s["losses"]), str(s["byes"]),
         _fmt_pts(s["buchholz"]), _fmt_pts(s["sonneborn_berger"])]
        for s in standings
    ]
    return table_pdf(f"{tournament_name} - Standings", subtitle,
                     STANDINGS_HEADERS, rows,
                     [1.0, 3.6, 2.6, 1.3, 1.0, 1.1, 1.2, 1.0, 1.6, 2.0])


# -- pairings -----------------------------------------------------------------

def pairings_csv(games: list[dict], names: dict[int, str]) -> bytes:
    return _csv_bytes(PAIRING_HEADERS, _pairing_rows(games, names))


def pairings_pdf(tournament_name: str, round_no: int,
                 games: list[dict], names: dict[int, str]) -> bytes:
    rows = [[str(c) for c in row] for row in _pairing_rows(games, names)]
    return table_pdf(f"{tournament_name} - Round {round_no} Pairings", "",
                     PAIRING_HEADERS, rows, [1.0, 4.0, 4.0, 2.0])


# -- complete tournament ------------------------------------------------------

def tournament_zip(tournament: dict, players: list[dict], rounds: list[dict],
                   games_by_round: dict[int, list[dict]],
                   standings: list[dict]) -> bytes:
    """Single ZIP with tournament info, every round, and final standings."""
    names = {p["id"]: p["name"] for p in players}
    info = {
        "name": tournament["name"],
        "rounds_planned": tournament["num_rounds"],
        "rounds_generated": len(rounds),
        "created_at": tournament["created_at"],
        "players": [{"name": p["name"], "team": p.get("team", ""),
                     "status": p.get("status", "active")} for p in players],
        "results": {
            f"round_{n}": [
                {
                    "board": g["board"],
                    "white": names[g["white"]],
                    "black": names[g["black"]] if g["black"] else None,
                    "result": g["result"],
                }
                for g in games
            ]
            for n, games in games_by_round.items()
        },
        "final_standings": standings,
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("tournament.json", json.dumps(info, indent=2, ensure_ascii=False))
        zf.writestr("standings.csv", standings_csv(standings))
        zf.writestr("standings.xlsx", standings_xlsx(standings))
        zf.writestr("standings.pdf",
                    standings_pdf(tournament["name"], "Final standings", standings))
        for n, games in games_by_round.items():
            zf.writestr(f"rounds/round_{n:02d}_pairings.csv",
                        pairings_csv(games, names))
            zf.writestr(f"rounds/round_{n:02d}_pairings.pdf",
                        pairings_pdf(tournament["name"], n, games, names))
    return buf.getvalue()
