/* Generates browser-side exports (docs/exports.js) under Node and writes them
   to disk so their integrity can be validated. Pairs with test_exports_js.py,
   which opens the XLSX/ZIP with Python's zipfile (verifying CRCs) and checks
   the PDF structure. Run via test_exports_js.py, or standalone:
       node tests/test_exports_js.js <outdir>
*/
"use strict";
const fs = require("fs");
const path = require("path");

// exports.js is a browser IIFE invoked with (window); provide a target object.
global.window = {};
const Swiss = require(path.join(__dirname, "..", "docs", "swiss.js"));
require(path.join(__dirname, "..", "docs", "exports.js"));
const E = global.window.Exports;

// Build a small finished tournament with swiss.js so the data is realistic.
const players = [
  { id: 1, name: "John Smith" }, { id: 2, name: "Sarah Jones" },
  { id: 3, name: "Mike Brown" }, { id: 4, name: "David Wilson" },
  { id: 5, name: "Emma Field" },
];
const rng = Swiss.makeRng(7);
const games = [];
const rounds = [];
let gid = 1;
for (let r = 1; r <= 3; r++) {
  const states = Swiss.buildPlayerStates(players, games);
  const p = Swiss.pairRound(states, rng);
  rounds.push({ number: r, finalized: 1 });
  p.boards.forEach(([w, b], i) => {
    const result = rng.choice([Swiss.WHITE_WIN, Swiss.BLACK_WIN, Swiss.DRAW]);
    games.push({ id: gid++, round: r, board: i + 1, white: w, black: b, result });
  });
  if (p.bye !== null) games.push({ id: gid++, round: r, board: null, white: p.bye, black: null, result: "BYE" });
}
const snap = {
  tournament: { name: "Node Export Test", num_rounds: 3, created_at: new Date().toISOString() },
  players, games, rounds,
};
const standings = Swiss.computeStandings(players, games);

const outdir = process.argv[2] || ".";
fs.writeFileSync(path.join(outdir, "out.csv"), E.standingsCsv(standings));
fs.writeFileSync(path.join(outdir, "out.xlsx"), Buffer.from(E.standingsXlsx(standings)));
fs.writeFileSync(path.join(outdir, "out.pdf"), Buffer.from(E.standingsPdf("Node Export Test", "After round 3", standings)));
fs.writeFileSync(path.join(outdir, "out.zip"), Buffer.from(E.tournamentZip(snap, standings)));
console.log("wrote out.csv/out.xlsx/out.pdf/out.zip to " + outdir);
