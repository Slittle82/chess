/* Browser persistence + tournament orchestration (GitHub Pages version).

   Mirrors tournament/db.py + the request handlers in tournament/server.py,
   but stores everything in localStorage instead of SQLite. Every mutating
   call saves immediately, so data survives a page reload. All functions
   return the same "state" shape the UI expects, and throw Error (with a
   user-facing message) on validation problems — matching the API server.
*/
(function (root) {
  "use strict";
  const Swiss = root.Swiss;

  const KEY = "swiss_tournament_v1";
  const MAX_PLAYERS = 500;
  const MIN_PLAYERS = 2;
  const MAX_ROUNDS = 20;

  function emptyStore() {
    return { tournament: null, players: [], games: [], rounds: [], nextId: 1 };
  }

  function load() {
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw) return emptyStore();
      const store = JSON.parse(raw);
      // Tournaments saved before player status existed: everyone is active.
      (store.players || []).forEach((p) => { if (!p.status) p.status = Swiss.ACTIVE; });
      return store;
    } catch (e) {
      return emptyStore();
    }
  }
  function save(store) { localStorage.setItem(KEY, JSON.stringify(store)); }

  // ---- helpers mirroring db.py --------------------------------------------

  function currentRound(store) {
    return store.rounds.reduce((m, r) => Math.max(m, r.number), 0);
  }
  function roundComplete(store, number) {
    return store.games
      .filter((g) => g.round === number && g.black !== null)
      .every((g) => g.result);
  }
  function gamesByRound(store, number) {
    return store.games
      .filter((g) => g.round === number)
      .sort((a, b) => (a.board === null) - (b.board === null) || (a.board - b.board));
  }

  // ---- validation (mirrors server._validate_setup) ------------------------

  const norm = (s) => (s || "").trim().replace(/\s+/g, " ");

  function validateSetup(name, rounds, players) {
    name = (name || "").trim();
    if (!name) throw new Error("Tournament name is required.");
    rounds = parseInt(rounds, 10);
    if (Number.isNaN(rounds)) throw new Error("Number of rounds must be a whole number.");
    // Each entry may be a plain name string or a {name, team} object.
    const cleaned = (players || []).map((p) => (
      typeof p === "object" && p !== null
        ? { name: norm(p.name), team: norm(p.team) }
        : { name: norm(p), team: "" }
    )).filter((p) => p.name);
    if (cleaned.length < MIN_PLAYERS) throw new Error(`At least ${MIN_PLAYERS} players are required.`);
    if (cleaned.length > MAX_PLAYERS) throw new Error(`No more than ${MAX_PLAYERS} players are supported.`);
    const lowered = cleaned.map((p) => p.name.toLowerCase());
    const dupes = [...new Set(lowered.filter((p, i) => lowered.indexOf(p) !== i))];
    if (dupes.length) throw new Error("Duplicate player names: " + dupes.sort().join(", "));
    const maxRounds = Math.min(MAX_ROUNDS, cleaned.length % 2 ? cleaned.length : cleaned.length - 1);
    if (rounds < 1 || rounds > maxRounds) {
      throw new Error(`Rounds must be between 1 and ${maxRounds} for ${cleaned.length} players.`);
    }
    return { name, rounds, players: cleaned };
  }

  // ---- state assembly (mirrors server._state) -----------------------------

  function buildState(store) {
    if (!store.tournament) return { tournament: null };
    const current = currentRound(store);
    const standings = Swiss.computeStandings(store.players, store.games);
    Swiss.addRankMovement(standings, store.players, store.games);
    return {
      tournament: store.tournament,
      players: store.players,
      rounds: store.rounds,
      current_round: current,
      current_complete: current ? roundComplete(store, current) : false,
      games: store.games,
      standings,
    };
  }

  // ---- mutations -----------------------------------------------------------

  function createTournament(body) {
    const store = load();
    if (store.tournament) {
      throw new Error("A tournament already exists. Delete it first (Setup page) to start a new one.");
    }
    const { name, rounds, players } = validateSetup(body.name, body.rounds, body.players);
    const fresh = emptyStore();
    fresh.tournament = { name, num_rounds: rounds, created_at: new Date().toISOString() };
    fresh.players = players.map((p, i) => ({
      id: i + 1, name: p.name, team: p.team || "", status: Swiss.ACTIVE,
    }));
    fresh.nextId = 1;
    save(fresh);
    return buildState(fresh);
  }

  function deleteTournament() {
    save(emptyStore());
    return buildState(emptyStore());
  }

  function saveRound(store, number, boards, bye) {
    store.rounds.push({ number, finalized: 0 });
    boards.forEach(([w, b], i) => {
      store.games.push({ id: store.nextId++, round: number, board: i + 1, white: w, black: b, result: null });
    });
    if (bye !== null && bye !== undefined) {
      store.games.push({ id: store.nextId++, round: number, board: null, white: bye, black: null, result: "BYE" });
    }
  }

  function nextRound() {
    const store = load();
    if (!store.tournament) throw new Error("No tournament exists yet.");
    const current = currentRound(store);
    if (current >= store.tournament.num_rounds) {
      throw new Error("All rounds have already been generated.");
    }
    if (current && !roundComplete(store, current)) {
      throw new Error(`Enter all results for round ${current} before generating the next round.`);
    }
    const active = store.players.filter((p) => p.status === Swiss.ACTIVE).length;
    if (active < MIN_PLAYERS) {
      throw new Error(`At least ${MIN_PLAYERS} active players are needed to pair a round. ` +
        "Resume or add players first.");
    }
    if (current) {
      const r = store.rounds.find((x) => x.number === current);
      if (r) r.finalized = 1;
    }
    const states = Swiss.buildPlayerStates(store.players, store.games);
    const pairing = Swiss.pairRound(states, Swiss.makeRng());
    saveRound(store, current + 1, pairing.boards, pairing.bye);
    save(store);
    const state = buildState(store);
    state.warnings = pairing.warnings;
    return state;
  }

  function setResult(body) {
    const store = load();
    const result = body.result;
    if (result !== null && result !== undefined && !Swiss.VALID_RESULTS.includes(result)) {
      throw new Error("Result must be 1-0, 0-1 or 1/2-1/2.");
    }
    const game = store.games.find((g) => g.id === body.game_id);
    if (!game) throw new Error("Unknown game.");
    if (game.black === null) throw new Error("A bye result cannot be changed.");
    game.result = result === undefined ? null : result;
    save(store);
    const state = buildState(store);
    if (game.round < currentRound(store)) {
      state.warnings = [
        `Round ${game.round} was edited. Standings are recalculated automatically, ` +
        `but rounds after ${game.round} were paired using the old results.`,
      ];
    }
    return state;
  }

  function truncateRounds(body) {
    const store = load();
    const after = parseInt(body.after, 10);
    if (Number.isNaN(after) || after < 1 || after > currentRound(store)) {
      throw new Error("Invalid round number.");
    }
    store.games = store.games.filter((g) => g.round <= after);
    store.rounds = store.rounds.filter((r) => r.number <= after);
    save(store);
    return buildState(store);
  }

  // ---- players (editable at any time; mirrors server player endpoints) ----

  function findPlayer(store, id) {
    if (!store.tournament) throw new Error("No tournament exists yet.");
    const player = store.players.find((p) => p.id === Number(id));
    if (!player) throw new Error("Unknown player.");
    return player;
  }

  function checkName(store, name, excludeId) {
    if (!name) throw new Error("Player name is required.");
    const clash = store.players.find((p) =>
      p.id !== excludeId && p.name.toLowerCase() === name.toLowerCase());
    if (clash) throw new Error(`A player called '${clash.name}' is already registered.`);
  }

  function addPlayer(body) {
    const store = load();
    if (!store.tournament) throw new Error("No tournament exists yet.");
    const name = norm(body.name), team = norm(body.team);
    checkName(store, name, null);
    if (store.players.length >= MAX_PLAYERS) {
      throw new Error(`No more than ${MAX_PLAYERS} players are supported.`);
    }
    const id = store.players.reduce((m, p) => Math.max(m, p.id), 0) + 1;
    store.players.push({ id, name, team, status: Swiss.ACTIVE });
    // A late entry gets a half-point bye for every round already paired,
    // unless the caller opts out with half_point_byes: false.
    if (body.half_point_byes !== false) {
      for (let r = 1; r <= currentRound(store); r++) {
        store.games.push({ id: store.nextId++, round: r, board: null, white: id, black: null,
                           result: Swiss.HALF_BYE });
      }
    }
    save(store);
    return buildState(store);
  }

  function updatePlayer(body) {
    const store = load();
    const player = findPlayer(store, body.id);
    const name = norm(body.name), team = norm(body.team);
    checkName(store, name, player.id);
    player.name = name;
    player.team = team;
    save(store);
    return buildState(store);
  }

  function setPlayerStatus(body) {
    const store = load();
    const player = findPlayer(store, body.id);
    if (!Swiss.STATUSES.includes(body.status)) {
      throw new Error("Status must be active, paused or withdrawn.");
    }
    player.status = body.status;
    save(store);
    return buildState(store);
  }

  function removePlayer(body) {
    const store = load();
    const player = findPlayer(store, body.id);
    // Half-point byes for missed rounds don't count: the player was never paired.
    const paired = (g) => (g.white === player.id || g.black === player.id) &&
                          g.result !== Swiss.HALF_BYE;
    if (store.games.some(paired)) {
      throw new Error(`${player.name} has already been paired, so cannot be removed. ` +
        "Mark them as withdrawn instead.");
    }
    store.games = store.games.filter((g) => g.white !== player.id);
    store.players = store.players.filter((p) => p.id !== player.id);
    save(store);
    return buildState(store);
  }

  // ---- sample tournament (mirrors tournament/sample.py) --------------------

  function loadSample() {
    const store = load();
    if (store.tournament) {
      throw new Error("Delete the current tournament before loading the sample.");
    }
    const NAMES = [
      ["John Smith", "Knights"], ["Sarah Jones", "Bishops"], ["Mike Brown", "Rooks"],
      ["David Wilson", "Knights"], ["Emma Taylor", "Bishops"], ["James Lee", "Rooks"],
      ["Olivia Clark", "Knights"], ["Daniel Harris", "Bishops"], ["Sophie Walker", "Rooks"]];
    const fresh = emptyStore();
    fresh.tournament = {
      name: "Springfield Club Championship (Sample)",
      num_rounds: 5,
      created_at: new Date().toISOString(),
    };
    fresh.players = NAMES.map(([n, t], i) => ({ id: i + 1, name: n, team: t, status: Swiss.ACTIVE }));
    const rng = Swiss.makeRng(2026);
    for (let round = 1; round <= 2; round++) {
      const states = Swiss.buildPlayerStates(fresh.players, fresh.games);
      const pairing = Swiss.pairRound(states, rng);
      saveRound(fresh, round, pairing.boards, pairing.bye);
      for (const g of gamesByRound(fresh, round)) {
        if (g.black === null) continue;
        g.result = rng.choices([Swiss.WHITE_WIN, Swiss.BLACK_WIN, Swiss.DRAW], [40, 35, 25]);
      }
      const r = fresh.rounds.find((x) => x.number === round);
      if (r) r.finalized = 1;
    }
    const states = Swiss.buildPlayerStates(fresh.players, fresh.games);
    const pairing = Swiss.pairRound(states, rng);
    saveRound(fresh, 3, pairing.boards, pairing.bye);
    save(fresh);
    return buildState(fresh);
  }

  // Read-only snapshot for exports.
  function snapshot() { return load(); }

  root.Store = {
    getState() { return buildState(load()); },
    createTournament, deleteTournament, loadSample,
    nextRound, setResult, truncateRounds,
    addPlayer, updatePlayer, setPlayerStatus, removePlayer,
    snapshot, gamesByRound,
  };
})(window);
