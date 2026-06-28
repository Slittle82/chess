"""End-to-end smoke test: drives the real HTTP server through a full
tournament against a temporary database. Not part of the unit suite —
run directly:  python tests/smoke_e2e.py
"""

import io
import json
import sys
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tournament.server import make_server

checks = 0


def ok(cond, label):
    global checks
    assert cond, f"FAILED: {label}"
    checks += 1
    print(f"  ok  {label}")


def main():
    tmp = Path(tempfile.mkdtemp()) / "smoke.db"
    server = make_server(db_path=tmp, port=0)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def call(method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as res:
                raw = res.read()
                return res.status, raw
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def jcall(method, path, body=None):
        status, raw = call(method, path, body)
        return status, json.loads(raw)

    # Static UI
    status, raw = call("GET", "/")
    ok(status == 200 and b"Swiss Tournament Manager" in raw, "serves index.html")
    status, _ = call("GET", "/../app.py")
    ok(status == 404, "blocks path traversal")

    # Empty state
    status, data = jcall("GET", "/api/state")
    ok(status == 200 and data["tournament"] is None, "empty state")

    # Validation
    status, data = jcall("POST", "/api/tournament",
                         {"name": "", "rounds": 3, "players": ["A", "B"]})
    ok(status == 400, "rejects empty name")
    status, data = jcall("POST", "/api/tournament",
                         {"name": "T", "rounds": 3, "players": ["A", "a", "B"]})
    ok(status == 400 and "Duplicate" in data["error"], "rejects duplicate names")
    status, data = jcall("POST", "/api/tournament",
                         {"name": "T", "rounds": 9, "players": ["A", "B", "C", "D"]})
    ok(status == 400, "rejects too many rounds for field size")

    # Create 5-player, 3-round tournament (odd -> byes) with team names.
    players = [
        {"name": "John Smith", "team": "Knights"},
        {"name": "Sarah Jones", "team": "Bishops"},
        {"name": "Mike Brown", "team": "Rooks"},
        {"name": "David Wilson", "team": "Knights"},
        {"name": "Emma Field", "team": ""},
    ]
    status, data = jcall("POST", "/api/tournament",
                         {"name": "Club Open 2026", "rounds": 3, "players": players})
    ok(status == 200 and len(data["players"]) == 5, "creates tournament")
    teams = {p["name"]: p.get("team") for p in data["players"]}
    ok(teams.get("John Smith") == "Knights", "team stored on player")
    ok(all("team" in s for s in data["standings"]), "standings carry team field")
    status, _ = jcall("POST", "/api/tournament",
                      {"name": "Another", "rounds": 2, "players": ["X", "Y"]})
    ok(status == 409, "rejects second tournament")

    # Round flow
    status, data = jcall("POST", "/api/rounds/next")
    ok(status == 200 and data["current_round"] == 1, "generates round 1")
    games = [g for g in data["games"] if g["round"] == 1 and g["black"] is not None]
    byes = [g for g in data["games"] if g["round"] == 1 and g["black"] is None]
    ok(len(games) == 2 and len(byes) == 1, "round 1 has 2 boards + 1 bye")

    status, data = jcall("POST", "/api/rounds/next")
    ok(status == 400 and "results" in data["error"], "blocks round 2 until results in")

    for g in games:
        status, data = jcall("POST", "/api/result", {"game_id": g["id"], "result": "1-0"})
        ok(status == 200, f"sets result board {g['board']}")
    status, data = jcall("POST", "/api/result",
                         {"game_id": games[0]["id"], "result": "9-9"})
    ok(status == 400, "rejects invalid result value")
    status, data = jcall("POST", "/api/result", {"game_id": byes[0]["id"], "result": "1-0"})
    ok(status == 400, "bye result cannot be changed")

    status, data = jcall("POST", "/api/rounds/next")
    ok(status == 200 and data["current_round"] == 2, "generates round 2")
    bye_r2 = [g for g in data["games"] if g["round"] == 2 and g["black"] is None]
    ok(bye_r2 and bye_r2[0]["white"] != byes[0]["white"], "different player gets round-2 bye")

    # Standings sanity: bye + win = 2 points possible max after r1+bye
    standings = data["standings"]
    ok(standings[0]["rank"] == 1 and standings[0]["points"] >= 1.0, "standings ranked")

    # Edit a past (round 1) result -> warning, standings recalc
    status, data = jcall("POST", "/api/result",
                         {"game_id": games[0]["id"], "result": "0-1"})
    ok(status == 200 and data.get("warnings"), "past-round edit warns about later pairings")

    # Truncate round 2 and regenerate
    status, data = jcall("POST", "/api/rounds/truncate", {"after": 1})
    ok(status == 200 and data["current_round"] == 1, "truncates later rounds")
    status, data = jcall("POST", "/api/rounds/next")
    ok(status == 200 and data["current_round"] == 2, "re-pairs round 2 after edit")

    # Finish rounds 2 and 3
    for rnd in (2, 3):
        status, data = jcall("GET", "/api/state")
        for g in data["games"]:
            if g["round"] == rnd and g["black"] is not None and not g["result"]:
                jcall("POST", "/api/result", {"game_id": g["id"], "result": "1/2-1/2"})
        if rnd < 3:
            status, data = jcall("POST", "/api/rounds/next")
            ok(status == 200, f"generates round {rnd + 1}")
    status, data = jcall("POST", "/api/rounds/next")
    ok(status == 400, "cannot exceed planned rounds")

    # Exports
    status, raw = call("GET", "/api/export/standings.csv")
    ok(status == 200 and b"Rank,Player,Team,Points" in raw, "standings CSV has Team column")
    ok(b"Knights" in raw, "standings CSV includes team values")
    status, raw = call("GET", "/api/export/standings.xlsx")
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = zf.namelist()
        ok("xl/workbook.xml" in names and not zf.testzip(), "standings XLSX is a valid workbook")
    status, raw = call("GET", "/api/export/standings.pdf")
    ok(raw.startswith(b"%PDF-1.4") and raw.rstrip().endswith(b"%%EOF"), "standings PDF valid")
    status, raw = call("GET", "/api/export/pairings.csv?round=2")
    ok(status == 200 and b"Board,White,Black" in raw, "pairings CSV")
    status, raw = call("GET", "/api/export/pairings.pdf?round=2")
    ok(raw.startswith(b"%PDF-1.4"), "pairings PDF")
    status, raw = call("GET", "/api/export/tournament.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = zf.namelist()
        info = json.loads(zf.read("tournament.json"))
        ok("standings.pdf" in names and "rounds/round_01_pairings.csv" in names,
           "ZIP contains rounds + standings")
        ok(info["name"] == "Club Open 2026" and len(info["final_standings"]) == 5,
           "ZIP tournament.json complete")

    # Persistence: same db file, new server instance
    server.shutdown()
    server2 = make_server(db_path=tmp, port=0)
    port2 = server2.server_address[1]
    threading.Thread(target=server2.serve_forever, daemon=True).start()
    base2 = f"http://127.0.0.1:{port2}"
    with urllib.request.urlopen(base2 + "/api/state") as res:
        data = json.loads(res.read())
    ok(data["tournament"]["name"] == "Club Open 2026" and data["current_round"] == 3,
       "data survives restart")
    server2.shutdown()

    # Sample tournament on a fresh db
    tmp2 = Path(tempfile.mkdtemp()) / "sample.db"
    server3 = make_server(db_path=tmp2, port=0)
    port3 = server3.server_address[1]
    threading.Thread(target=server3.serve_forever, daemon=True).start()
    req = urllib.request.Request(f"http://127.0.0.1:{port3}/api/sample", data=b"{}",
                                 method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as res:
        data = json.loads(res.read())
    ok(data["tournament"]["name"].startswith("Springfield") and data["current_round"] == 3,
       "sample tournament loads with 2 played rounds + round 3 ready")
    server3.shutdown()

    print(f"\nAll {checks} smoke checks passed.")


if __name__ == "__main__":
    main()
