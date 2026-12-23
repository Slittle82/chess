/* Node unit tests for the browser Swiss engine (docs/swiss.js).
   Mirrors the Python suite's key invariants. Run:  node tests/test_swiss_js.js */
"use strict";
const path = require("path");
const S = require(path.join(__dirname, "..", "docs", "swiss.js"));

let passed = 0;
function ok(cond, label) {
  if (!cond) { console.error("FAILED: " + label); process.exit(1); }
  passed++;
  console.log("  ok  " + label);
}

function makePlayers(n) {
  return Array.from({ length: n }, (_, i) =>
    ({ id: i + 1, name: "Player " + String(i + 1).padStart(3, "0") }));
}

function simulate(nPlayers, nRounds, seed, decide) {
  const rng = S.makeRng(seed);
  const players = makePlayers(nPlayers);
  decide = decide || (() => rng.choice([S.WHITE_WIN, S.BLACK_WIN, S.DRAW]));
  const results = [];
  for (let r = 1; r <= nRounds; r++) {
    const states = S.buildPlayerStates(players, results);
    const pairing = S.pairRound(states, rng);
    for (const [w, b] of pairing.boards) {
      results.push({ round: r, white: w, black: b, result: decide(w, b) });
    }
    if (pairing.bye !== null) {
      results.push({ round: r, white: pairing.bye, black: null, result: S.BYE });
    }
  }
  return { players, results };
}

function assertNoRematch(n, rounds, seed) {
  const { results } = simulate(n, rounds, seed);
  const met = new Set();
  for (const g of results) {
    if (g.black === null) continue;
    const key = [g.white, g.black].sort((a, b) => a - b).join("-");
    ok(!met.has(key), `no rematch (${n}p/${rounds}r): ${key}`);
    met.add(key);
  }
}

// Round 1 structure
(() => {
  const states = S.buildPlayerStates(makePlayers(8), []);
  const p = S.pairRound(states, S.makeRng(1));
  ok(p.boards.length === 4 && p.bye === null, "8 players -> 4 boards, no bye");
})();
(() => {
  const states = S.buildPlayerStates(makePlayers(9), []);
  const p = S.pairRound(states, S.makeRng(1));
  ok(p.boards.length === 4 && p.bye !== null, "9 players -> 4 boards + bye");
})();

// No rematches across full events (only check the final invariant per event)
(() => {
  const cases = [[8, 7, 7], [9, 5, 11], [20, 10, 3], [50, 12, 5]];
  for (const [n, r, seed] of cases) {
    const { results } = simulate(n, r, seed);
    const met = new Set();
    let clean = true;
    for (const g of results) {
      if (g.black === null) continue;
      const key = [g.white, g.black].sort((a, b) => a - b).join("-");
      if (met.has(key)) clean = false;
      met.add(key);
    }
    ok(clean, `no rematches across ${n} players / ${r} rounds`);
  }
})();

// Bye rules: 5 players over 4 rounds -> 4 distinct bye recipients
(() => {
  const { results } = simulate(5, 4, 11, () => S.WHITE_WIN);
  const byes = results.filter((g) => g.black === null).map((g) => g.white);
  ok(byes.length === 4 && new Set(byes).size === 4, "5p/4r: four distinct byes");
})();

// Winners play winners in round 2
(() => {
  const players = makePlayers(8);
  const results = [
    { round: 1, white: 1, black: 5, result: S.WHITE_WIN },
    { round: 1, white: 2, black: 6, result: S.WHITE_WIN },
    { round: 1, white: 3, black: 7, result: S.WHITE_WIN },
    { round: 1, white: 4, black: 8, result: S.WHITE_WIN },
  ];
  const states = S.buildPlayerStates(players, results);
  const p = S.pairRound(states, S.makeRng(0));
  const sameScore = p.boards.every(([w, b]) => states[w].score === states[b].score);
  ok(sameScore, "round 2 pairs within score groups");
})();

// Board ordering: strongest first
(() => {
  const players = makePlayers(8);
  const results = [
    { round: 1, white: 1, black: 5, result: S.WHITE_WIN },
    { round: 1, white: 2, black: 6, result: S.WHITE_WIN },
    { round: 1, white: 3, black: 7, result: S.DRAW },
    { round: 1, white: 4, black: 8, result: S.BLACK_WIN },
  ];
  const states = S.buildPlayerStates(players, results);
  const p = S.pairRound(states, S.makeRng(0));
  const scores = p.boards.map(([w, b]) => Math.max(states[w].score, states[b].score));
  const sorted = scores.slice().sort((a, b) => b - a);
  ok(JSON.stringify(scores) === JSON.stringify(sorted), "boards ordered strongest first");
})();

// Standings + tiebreaks (parity with Python test values)
(() => {
  const players = [
    { id: 1, name: "Alice" }, { id: 2, name: "Bob" },
    { id: 3, name: "Carol" }, { id: 4, name: "Dave" },
  ];
  const results = [
    { round: 1, white: 1, black: 2, result: S.WHITE_WIN },
    { round: 1, white: 3, black: 4, result: S.DRAW },
    { round: 2, white: 1, black: 3, result: S.WHITE_WIN },
    { round: 2, white: 4, black: 2, result: S.BLACK_WIN },
  ];
  const rows = {};
  for (const r of S.computeStandings(players, results)) rows[r.player] = r;
  ok(rows.Alice.points === 2.0 && rows.Bob.points === 1.0, "points correct");
  ok(rows.Alice.buchholz === 1.5 && rows.Bob.buchholz === 2.5, "Buchholz correct");
  ok(rows.Alice.sonneborn_berger === 1.5 && rows.Carol.sonneborn_berger === 0.25,
     "Sonneborn-Berger correct");
  ok(rows.Alice.rank === 1 && rows.Carol.rank < rows.Dave.rank,
     "ranking + alphabetical tiebreak");
})();

// Color balance over a full event
(() => {
  const { players, results } = simulate(16, 8, 9);
  const states = S.buildPlayerStates(players, results);
  const balanced = Object.values(states).every((st) => {
    let w = 0, b = 0;
    for (const c of st.colors) { if (c === "W") w++; else b++; }
    return Math.abs(w - b) <= 2;
  });
  ok(balanced, "color difference within 2 for all players");
})();

// Player status: only active players are paired; standings keep everyone
(() => {
  const players = makePlayers(6);
  const r1 = [
    { round: 1, white: 1, black: 2, result: S.WHITE_WIN },
    { round: 1, white: 3, black: 4, result: S.DRAW },
    { round: 1, white: 5, black: 6, result: S.BLACK_WIN },
  ];
  players[1].status = S.PAUSED;
  players[4].status = S.WITHDRAWN;
  const p = S.pairRound(S.buildPlayerStates(players, r1), S.makeRng(1));
  const ids = new Set(p.boards.flat());
  ok(p.boards.length === 2 && p.bye === null && !ids.has(2) && !ids.has(5),
     "paused + withdrawn players are not paired");
  const rows = S.computeStandings(players, r1);
  ok(rows.length === 6 && rows.find((r) => r.id === 5).status === S.WITHDRAWN,
     "withdrawn player stays in standings with status");

  const late = makePlayers(6).concat([{ id: 7, name: "Late" }]);
  const p2 = S.pairRound(S.buildPlayerStates(late, r1), S.makeRng(1));
  const ids2 = new Set(p2.boards.flat().concat(p2.bye === null ? [] : [p2.bye]));
  ok(ids2.size === 7 && ids2.has(7), "late entry is paired in the next round");
})();

// Half-point byes for a late entry's missed rounds
(() => {
  const players = makePlayers(4).concat([{ id: 5, name: "Late Entry" }]);
  const results = [
    { round: 1, white: 1, black: 2, result: S.DRAW },
    { round: 1, white: 3, black: 4, result: S.DRAW },
    { round: 1, white: 5, black: null, result: S.HALF_BYE },
  ];
  const st = S.buildPlayerStates(players, results)[5];
  ok(st.score === 0.5 && st.half_byes === 1 && st.byes === 0, "half-point bye scores 0.5");
  const p = S.pairRound(S.buildPlayerStates(players, results), S.makeRng(3));
  ok(p.bye === 5 && p.warnings.length === 0, "half-point bye does not block the pairing bye");
  const row = S.computeStandings(players, results).find((r) => r.id === 5);
  ok(row.byes === 1 && row.half_byes === 1 && row.points === 0.5, "standings count half-point byes");
})();

console.log(`\nAll ${passed} JS engine checks passed.`);
