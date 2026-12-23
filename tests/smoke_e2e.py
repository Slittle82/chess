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
    ok(status == 200 and b"Little-Chess" in raw, "serves index.html")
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

    # Player management on a fresh db: rename, late entry, pause, withdraw.
    tmp_pm = Path(tempfile.mkdtemp()) / "players.db"
    server_pm = make_server(db_path=tmp_pm, port=0)
    threading.Thread(target=server_pm.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server_pm.server_address[1]}"
    status, data = jcall("POST", "/api/players", {"name": "Too Early"})
    ok(status == 400, "cannot add a player before a tournament exists")
    status, data = jcall("POST", "/api/tournament", {
        "name": "Player Mgmt", "rounds": 3,
        "players": ["Jhon Smith", "Sarah Jones", "Mike Brown", "David Wilson"]})
    ids = {p["name"]: p["id"] for p in data["players"]}
    ok(all(p["status"] == "active" for p in data["players"]), "players start active")

    status, data = jcall("POST", "/api/rounds/next")
    r1 = [g for g in data["games"] if g["round"] == 1]
    for g in r1:
        jcall("POST", "/api/result", {"game_id": g["id"], "result": "1-0"})

    status, data = jcall("POST", "/api/players/update",
                         {"id": ids["Jhon Smith"], "name": " John   Smith ", "team": "Knights"})
    renamed = next(p for p in data["players"] if p["id"] == ids["Jhon Smith"])
    ok(status == 200 and renamed["name"] == "John Smith" and renamed["team"] == "Knights",
       "renames a player after round 1 (whitespace cleaned)")
    ok(any(s["player"] == "John Smith" for s in data["standings"]),
       "standings show the corrected name")
    status, data = jcall("POST", "/api/players/update",
                         {"id": ids["Jhon Smith"], "name": "sarah jones"})
    ok(status == 400 and "already registered" in data["error"], "rename rejects duplicate name")
    status, data = jcall("POST", "/api/players/update",
                         {"id": ids["Jhon Smith"], "name": "  "})
    ok(status == 400, "rename rejects empty name")
    status, data = jcall("POST", "/api/players/update", {"id": 999, "name": "Ghost"})
    ok(status == 404, "rename rejects unknown player")

    status, data = jcall("POST", "/api/players", {"name": "Late Lucy", "team": "Rooks"})
    ok(status == 200 and len(data["players"]) == 5, "adds a late entry after round 1")
    lucy = next(p for p in data["players"] if p["name"] == "Late Lucy")
    lucy_byes = [g for g in data["games"] if g["white"] == lucy["id"]]
    ok([(g["round"], g["result"]) for g in lucy_byes] == [(1, "HALF_BYE")],
       "late entry gets a half-point bye for the missed round")
    lucy_row = next(r for r in data["standings"] if r["id"] == lucy["id"])
    ok(lucy_row["points"] == 0.5 and lucy_row["half_byes"] == 1,
       "half-point bye scores 0.5 in standings")
    status, data = jcall("POST", "/api/players",
                         {"name": "No Byes Ned", "half_point_byes": False})
    ned = next(p for p in data["players"] if p["name"] == "No Byes Ned")
    ok(not any(g["white"] == ned["id"] for g in data["games"]),
       "late entry can opt out of half-point byes")
    status, raw = call("GET", "/api/export/pairings.csv?round=1")
    ok("Late Lucy,BYE,½ (late entry)" in raw.decode("utf-8"),
       "pairings CSV shows the half-point bye")
    jcall("POST", "/api/players/delete", {"id": ned["id"]})
    status, data = jcall("POST", "/api/players", {"name": "late lucy"})
    ok(status == 400, "late entry rejects duplicate name")
    status, data = jcall("POST", "/api/players", {"name": "Oops Added"})
    oops = next(p for p in data["players"] if p["name"] == "Oops Added")
    status, data = jcall("POST", "/api/players/delete", {"id": oops["id"]})
    ok(status == 200 and all(p["name"] != "Oops Added" for p in data["players"]),
       "removes a never-paired player")
    ok(not any(g["white"] == oops["id"] for g in data["games"]),
       "removing a late entry also removes their half-point byes")
    status, data = jcall("POST", "/api/players/delete", {"id": ids["Mike Brown"]})
    ok(status == 400 and "withdrawn" in data["error"], "cannot remove a player who has played")

    status, data = jcall("POST", "/api/players/status",
                         {"id": ids["Mike Brown"], "status": "paused"})
    ok(status == 200, "pauses a player")
    status, data = jcall("POST", "/api/players/status",
                         {"id": ids["David Wilson"], "status": "withdrawn"})
    ok(status == 200, "withdraws a player")
    withdrawn_row = next(s for s in data["standings"] if s["id"] == ids["David Wilson"])
    ok(withdrawn_row["status"] == "withdrawn", "standings carry player status")
    status, data = jcall("POST", "/api/players/status",
                         {"id": ids["David Wilson"], "status": "gone"})
    ok(status == 400, "rejects unknown status")

    status, data = jcall("POST", "/api/rounds/next")
    r2 = [g for g in data["games"] if g["round"] == 2]
    in_r2 = {g["white"] for g in r2} | {g["black"] for g in r2 if g["black"]}
    ok(status == 200 and in_r2 == {ids["Jhon Smith"], ids["Sarah Jones"], lucy["id"]},
       "round 2 pairs active players + late entry, skips paused/withdrawn")
    ok(sum(1 for g in r2 if g["black"] is None) == 1, "odd active field gets a bye")
    for g in r2:
        if g["black"] is not None:
            jcall("POST", "/api/result", {"game_id": g["id"], "result": "1/2-1/2"})

    for pid in (ids["Jhon Smith"], ids["Sarah Jones"]):
        jcall("POST", "/api/players/status", {"id": pid, "status": "paused"})
    status, data = jcall("POST", "/api/rounds/next")
    ok(status == 400 and "active players" in data["error"],
       "refuses to pair with fewer than two active players")
    for pid in (ids["Jhon Smith"], ids["Sarah Jones"], ids["Mike Brown"]):
        jcall("POST", "/api/players/status", {"id": pid, "status": "active"})
    status, data = jcall("POST", "/api/rounds/next")
    status, data = jcall("POST", "/api/players", {"name": "Very Late Vic"})
    vic = next(p for p in data["players"] if p["name"] == "Very Late Vic")
    ok(sorted(g["round"] for g in data["games"] if g["white"] == vic["id"]) == [1, 2, 3],
       "half-point byes cover every round already paired")
    r3 = [g for g in data["games"] if g["round"] == 3]
    in_r3 = {g["white"] for g in r3} | {g["black"] for g in r3 if g["black"]}
    ok(status == 200 and ids["Mike Brown"] in in_r3 and ids["David Wilson"] not in in_r3,
       "resumed player is paired again; withdrawn player still out")


    status, raw = call("GET", "/api/export/tournament.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        info = json.loads(zf.read("tournament.json"))
    ok({p["name"]: p["status"] for p in info["players"]}["David Wilson"] == "withdrawn",
       "ZIP tournament.json includes player status")
    server_pm.shutdown()

    # Status column migrates onto a database created before it existed.
    import sqlite3
    legacy = Path(tempfile.mkdtemp()) / "legacy.db"
    con = sqlite3.connect(legacy)
    con.executescript("""
        CREATE TABLE players (id INTEGER PRIMARY KEY AUTOINCREMENT,
                              name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                              team TEXT NOT NULL DEFAULT '');
        INSERT INTO players (name) VALUES ('Old Timer');
    """)
    con.commit()
    con.close()
    from tournament.db import TournamentDB
    ok(TournamentDB(legacy).get_players()[0]["status"] == "active",
       "legacy database gains status column (players default to active)")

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

    # Keep-alive: an endpoint that ignores its body must still consume it, or
    # the leftover bytes corrupt the next request on the same connection.
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port3)
    hdrs = {"Content-Type": "application/json"}
    conn.request("POST", "/api/players", body=json.dumps({"name": "Keep Alive"}), headers=hdrs)
    conn.getresponse().read()
    conn.request("DELETE", "/api/tournament", body="{}", headers=hdrs)
    conn.getresponse().read()
    conn.request("GET", "/api/state")
    res = conn.getresponse()
    ok(res.status == 200 and json.loads(res.read())["tournament"] is None,
       "requests after a body-ignoring endpoint work on the same connection")
    conn.close()
    server3.shutdown()

    print(f"\nAll {checks} smoke checks passed.")


if __name__ == "__main__":
    main()
