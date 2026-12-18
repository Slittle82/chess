/* Node tests for the browser store's player management (docs/store.js):
   rename, late entry, pause / withdraw / reinstate, remove, and legacy data.
   Run:  node tests/test_store_js.js */
"use strict";
const path = require("path");

// Minimal browser shims: an in-memory localStorage and a `window` global.
const mem = {};
global.localStorage = {
  getItem: (k) => (k in mem ? mem[k] : null),
  setItem: (k, v) => { mem[k] = String(v); },
};
global.window = global;
global.Swiss = require(path.join(__dirname, "..", "docs", "swiss.js"));
require(path.join(__dirname, "..", "docs", "store.js"));
const Store = global.Store;

let passed = 0;
function ok(cond, label) {
  if (!cond) { console.error("FAILED: " + label); process.exit(1); }
  passed++;
  console.log("  ok  " + label);
}
function throws(fn, pattern, label) {
  try { fn(); } catch (e) { ok(pattern.test(e.message), label + " (" + e.message + ")"); return; }
  ok(false, label + " (no error thrown)");
}
const byName = (state, name) => state.players.find((p) => p.name === name);
const inRound = (state, n) => {
  const ids = new Set();
  state.games.filter((g) => g.round === n).forEach((g) => {
    ids.add(g.white); if (g.black !== null) ids.add(g.black);
  });
  return ids;
};

throws(() => Store.addPlayer({ name: "Too Early" }), /No tournament/,
       "cannot add before a tournament exists");

let s = Store.createTournament({
  name: "Player Mgmt", rounds: 3,
  players: ["Jhon Smith", "Sarah Jones", "Mike Brown", "David Wilson"],
});
ok(s.players.every((p) => p.status === "active"), "players start active");
const ids = {};
s.players.forEach((p) => { ids[p.name] = p.id; });

s = Store.nextRound();
s.games.filter((g) => g.round === 1).forEach((g) => {
  s = Store.setResult({ game_id: g.id, result: "1-0" });
});

s = Store.updatePlayer({ id: ids["Jhon Smith"], name: " John   Smith ", team: "Knights" });
ok(byName(s, "John Smith") && byName(s, "John Smith").team === "Knights",
   "renames a player after round 1 (whitespace cleaned)");
ok(s.standings.some((r) => r.player === "John Smith"), "standings show corrected name");
throws(() => Store.updatePlayer({ id: ids["Jhon Smith"], name: "sarah jones" }),
       /already registered/, "rename rejects duplicate");
throws(() => Store.updatePlayer({ id: ids["Jhon Smith"], name: " " }),
       /required/, "rename rejects empty name");
throws(() => Store.updatePlayer({ id: 999, name: "Ghost" }), /Unknown player/,
       "rename rejects unknown player");

s = Store.addPlayer({ name: "Late Lucy", team: "Rooks" });
const lucy = byName(s, "Late Lucy");
ok(s.players.length === 5 && lucy.status === "active" && lucy.id === 5,
   "adds a late entry with a fresh id");
throws(() => Store.addPlayer({ name: "LATE LUCY" }), /already registered/,
       "late entry rejects duplicate name");
s = Store.addPlayer({ name: "Oops Added" });
s = Store.removePlayer({ id: byName(s, "Oops Added").id });
ok(!byName(s, "Oops Added"), "removes a never-paired player");
throws(() => Store.removePlayer({ id: ids["Mike Brown"] }), /withdrawn/,
       "cannot remove a player who has played");

s = Store.setPlayerStatus({ id: ids["Mike Brown"], status: "paused" });
s = Store.setPlayerStatus({ id: ids["David Wilson"], status: "withdrawn" });
ok(s.standings.find((r) => r.id === ids["David Wilson"]).status === "withdrawn",
   "standings carry player status");
throws(() => Store.setPlayerStatus({ id: ids["Mike Brown"], status: "gone" }),
       /Status must be/, "rejects unknown status");

s = Store.nextRound();
const r2 = inRound(s, 2);
ok(r2.size === 3 && r2.has(ids["Jhon Smith"]) && r2.has(ids["Sarah Jones"]) && r2.has(lucy.id),
   "round 2 pairs active players + late entry, skips paused/withdrawn");
s.games.filter((g) => g.round === 2 && g.black !== null).forEach((g) => {
  s = Store.setResult({ game_id: g.id, result: "1/2-1/2" });
});

Store.setPlayerStatus({ id: ids["Jhon Smith"], status: "paused" });
Store.setPlayerStatus({ id: ids["Sarah Jones"], status: "paused" });
throws(() => Store.nextRound(), /active players/,
       "refuses to pair with fewer than two active players");
["Jhon Smith", "Sarah Jones", "Mike Brown"].forEach((n) =>
  Store.setPlayerStatus({ id: ids[n], status: "active" }));
s = Store.nextRound();
const r3 = inRound(s, 3);
ok(r3.has(ids["Mike Brown"]) && !r3.has(ids["David Wilson"]),
   "resumed player paired again; withdrawn player still out");

// Data saved before player status existed loads with everyone active.
const raw = JSON.parse(mem.swiss_tournament_v1);
raw.players.forEach((p) => { delete p.status; });
mem.swiss_tournament_v1 = JSON.stringify(raw);
ok(Store.getState().players.every((p) => p.status === "active"),
   "legacy saved data defaults players to active");

console.log(`\nAll ${passed} JS store checks passed.`);
