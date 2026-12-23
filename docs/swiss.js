/* Swiss-system pairing engine and standings calculator (browser port).

   A faithful translation of tournament/swiss.py. Works both as a browser
   global and as a Node module (so it can be unit-tested with node).

   Game results: { round, white, black|null, result } where result is
   "1-0" | "0-1" | "1/2-1/2" | "BYE" | "HALF_BYE" | null.
   HALF_BYE is a half-point bye given to a late entry for each missed round.
*/
(function (root) {
  "use strict";

  const WHITE_WIN = "1-0";
  const BLACK_WIN = "0-1";
  const DRAW = "1/2-1/2";
  const BYE = "BYE";
  const HALF_BYE = "HALF_BYE";
  const VALID_RESULTS = [WHITE_WIN, BLACK_WIN, DRAW];
  // Player status: only ACTIVE players are paired (see swiss.py).
  const ACTIVE = "active";
  const PAUSED = "paused";
  const WITHDRAWN = "withdrawn";
  const STATUSES = [ACTIVE, PAUSED, WITHDRAWN];
  const MAX_SEARCH_NODES = 500000;

  // ---- Random source -------------------------------------------------------
  // mulberry32: tiny seedable PRNG so the sample tournament is reproducible.
  function makeRng(seed) {
    let s = seed === undefined ? (Math.random() * 2 ** 32) >>> 0 : seed >>> 0;
    const next = () => {
      s |= 0; s = (s + 0x6d2b79f5) | 0;
      let t = Math.imul(s ^ (s >>> 15), 1 | s);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    return {
      random: next,
      shuffle(arr) {
        for (let i = arr.length - 1; i > 0; i--) {
          const j = Math.floor(next() * (i + 1));
          [arr[i], arr[j]] = [arr[j], arr[i]];
        }
        return arr;
      },
      choice(arr) { return arr[Math.floor(next() * arr.length)]; },
      choices(items, weights) {
        const total = weights.reduce((a, b) => a + b, 0);
        let r = next() * total;
        for (let i = 0; i < items.length; i++) {
          r -= weights[i];
          if (r < 0) return items[i];
        }
        return items[items.length - 1];
      },
    };
  }

  // ---- Player state --------------------------------------------------------

  function newState(id, name, seed, team, status) {
    return {
      id, name, seed, team: team || "", status: status || ACTIVE,
      score: 0, wins: 0, draws: 0, losses: 0, byes: 0, half_byes: 0,
      opponents: [], colors: [], games: [],
    };
  }
  function colorDiff(st) {
    let w = 0, b = 0;
    for (const c of st.colors) { if (c === "W") w++; else if (c === "B") b++; }
    return w - b;
  }
  function lastTwoSame(st, color) {
    const n = st.colors.length;
    return n >= 2 && st.colors[n - 1] === color && st.colors[n - 2] === color;
  }

  function buildPlayerStates(players, results) {
    const states = {};
    players.forEach((p, i) => { states[p.id] = newState(p.id, p.name, i, p.team, p.status); });
    const ordered = results.slice().sort((a, b) => a.round - b.round);
    for (const game of ordered) {
      const result = game.result;
      if (result === null || result === undefined) continue;
      const white = states[game.white];
      if (result === HALF_BYE) {
        white.half_byes += 1;
        white.score += 0.5;
        continue;
      }
      if (result === BYE) {
        white.byes += 1;
        white.score += 1.0;
        continue;
      }
      const black = states[game.black];
      white.opponents.push(black.id);
      black.opponents.push(white.id);
      white.colors.push("W");
      black.colors.push("B");
      if (result === WHITE_WIN) {
        white.score += 1.0; white.wins += 1; black.losses += 1;
        white.games.push([black.id, 1.0]); black.games.push([white.id, 0.0]);
      } else if (result === BLACK_WIN) {
        black.score += 1.0; black.wins += 1; white.losses += 1;
        black.games.push([white.id, 1.0]); white.games.push([black.id, 0.0]);
      } else if (result === DRAW) {
        white.score += 0.5; black.score += 0.5;
        white.draws += 1; black.draws += 1;
        white.games.push([black.id, 0.5]); black.games.push([white.id, 0.5]);
      } else {
        throw new Error("Unknown result: " + result);
      }
    }
    return states;
  }

  // ---- Pairing -------------------------------------------------------------

  function rankingOrder(players) {
    return players.slice().sort((a, b) =>
      (b.score - a.score) || (a.seed - b.seed));
  }

  function selectBye(players, rng, firstRound) {
    const noByeYet = players.filter((p) => p.byes === 0);
    let warning = null;
    let pool = noByeYet;
    if (pool.length === 0) {
      pool = players;
      warning = "Every player has already received a bye; a second bye was unavoidable.";
    }
    if (firstRound) return [rng.choice(pool), warning];
    const ordered = rankingOrder(pool);
    return [ordered[ordered.length - 1], warning];
  }

  function pairNoRematch(ordered) {
    let visited = 0;
    function search(remaining) {
      if (remaining.length === 0) return [];
      visited += 1;
      if (visited > MAX_SEARCH_NODES) return null;
      const first = remaining[0];
      const rest = remaining.slice(1);
      const candidates = rest
        .filter((p) => !first.opponents.includes(p.id))
        .sort((a, b) =>
          (Math.abs(a.score - first.score) - Math.abs(b.score - first.score)) ||
          (a.seed - b.seed));
      for (const cand of candidates) {
        const sub = search(rest.filter((p) => p.id !== cand.id));
        if (sub !== null) return [[first, cand]].concat(sub);
      }
      return null;
    }
    return search(ordered);
  }

  function pairAllowRematch(ordered) {
    const remaining = ordered.slice();
    const pairs = [];
    while (remaining.length) {
      const first = remaining.shift();
      let best = null, bestKey = null;
      for (const p of remaining) {
        const key = [
          first.opponents.includes(p.id) ? 1 : 0,
          Math.abs(p.score - first.score),
          p.seed,
        ];
        if (bestKey === null || lexLess(key, bestKey)) { bestKey = key; best = p; }
      }
      remaining.splice(remaining.indexOf(best), 1);
      pairs.push([first, best]);
    }
    return pairs;
  }
  function lexLess(a, b) {
    for (let i = 0; i < a.length; i++) {
      if (a[i] < b[i]) return true;
      if (a[i] > b[i]) return false;
    }
    return false;
  }

  function assignColorsRandom(a, b, rng) {
    return rng.random() < 0.5 ? [a.id, b.id] : [b.id, a.id];
  }

  function assignColors(a, b, rng) {
    const aNeedsWhite = lastTwoSame(a, "B"), aNeedsBlack = lastTwoSame(a, "W");
    const bNeedsWhite = lastTwoSame(b, "B"), bNeedsBlack = lastTwoSame(b, "W");
    if (aNeedsWhite && !bNeedsWhite) return [a.id, b.id];
    if (bNeedsWhite && !aNeedsWhite) return [b.id, a.id];
    if (aNeedsBlack && !bNeedsBlack) return [b.id, a.id];
    if (bNeedsBlack && !aNeedsBlack) return [a.id, b.id];
    const da = colorDiff(a), db = colorDiff(b);
    if (da !== db) return da < db ? [a.id, b.id] : [b.id, a.id];
    const aLast = a.colors.length ? a.colors[a.colors.length - 1] : null;
    const bLast = b.colors.length ? b.colors[b.colors.length - 1] : null;
    if (aLast !== bLast) {
      if (aLast === "B" || bLast === "W") return [a.id, b.id];
      return [b.id, a.id];
    }
    return assignColorsRandom(a, b, rng);
  }

  function orderBoards(colored, states) {
    return colored.slice().sort((p1, p2) => {
      const w1 = states[p1[0]], b1 = states[p1[1]];
      const w2 = states[p2[0]], b2 = states[p2[1]];
      const k1 = [-Math.max(w1.score, b1.score), -(w1.score + b1.score), Math.min(w1.seed, b1.seed)];
      const k2 = [-Math.max(w2.score, b2.score), -(w2.score + b2.score), Math.min(w2.seed, b2.seed)];
      return lexLess(k1, k2) ? -1 : lexLess(k2, k1) ? 1 : 0;
    });
  }

  function pairRound(states, rng) {
    rng = rng || makeRng();
    let players = Object.values(states).filter((p) => p.status === ACTIVE);
    if (players.length < 2) {
      throw new Error("At least two active players are required to pair a round");
    }
    const warnings = [];
    const firstRound = players.every((p) => p.opponents.length === 0 && p.byes === 0);

    let byePlayer = null;
    if (players.length % 2 === 1) {
      const [bp, w] = selectBye(players, rng, firstRound);
      byePlayer = bp;
      if (w) warnings.push(w);
      players = players.filter((p) => p.id !== byePlayer.id);
    }

    if (firstRound) {
      rng.shuffle(players);
      const pairs = [];
      for (let i = 0; i < players.length; i += 2) pairs.push([players[i], players[i + 1]]);
      const boards = pairs.map(([a, b]) => assignColorsRandom(a, b, rng));
      rng.shuffle(boards);
      return { boards, bye: byePlayer ? byePlayer.id : null, warnings };
    }

    const ordered = rankingOrder(players);
    let pairs = pairNoRematch(ordered);
    if (pairs === null) {
      warnings.push("No pairing without rematches was possible this round; " +
        "some players meet for a second time.");
      pairs = pairAllowRematch(ordered);
    }
    const colored = pairs.map(([a, b]) => assignColors(a, b, rng));
    const boards = orderBoards(colored, states);
    return { boards, bye: byePlayer ? byePlayer.id : null, warnings };
  }

  // ---- Standings -----------------------------------------------------------

  function round2(x) { return Math.round(x * 100) / 100; }

  function computeStandings(players, results) {
    const states = buildPlayerStates(players, results);
    const list = Object.values(states);

    const buchholz = {}, sonneborn = {};
    for (const st of list) {
      buchholz[st.id] = st.opponents.reduce((s, opp) => s + states[opp].score, 0);
      sonneborn[st.id] = st.games.reduce((s, [opp, pts]) => s + states[opp].score * pts, 0);
    }

    const rows = list.map((st) => ({
      id: st.id, player: st.name, team: st.team, status: st.status, points: st.score,
      wins: st.wins, draws: st.draws, losses: st.losses,
      byes: st.byes + st.half_byes, half_byes: st.half_byes,
      buchholz: round2(buchholz[st.id]),
      sonneborn_berger: round2(sonneborn[st.id]),
    }));
    rows.sort((a, b) =>
      (b.points - a.points) ||
      (b.buchholz - a.buchholz) ||
      (b.sonneborn_berger - a.sonneborn_berger) ||
      (b.wins - a.wins) ||
      a.player.toLowerCase().localeCompare(b.player.toLowerCase()));
    rows.forEach((r, i) => { r.rank = i + 1; });
    return rows;
  }

  // Annotate standings with `movement` versus the previous round (places
  // gained: + up, - down, null when there is no earlier round to compare).
  function addRankMovement(standings, players, results) {
    const roundsWithResults = new Set(results.filter((g) => g.result).map((g) => g.round));
    if (roundsWithResults.size < 2) {
      standings.forEach((r) => { r.movement = null; });
      return standings;
    }
    const last = Math.max(...roundsWithResults);
    const prior = results.filter((g) => g.round < last);
    const prevRank = {};
    computeStandings(players, prior).forEach((r) => { prevRank[r.id] = r.rank; });
    standings.forEach((r) => {
      const before = prevRank[r.id];
      r.movement = before === undefined ? null : before - r.rank;
    });
    return standings;
  }

  const api = {
    WHITE_WIN, BLACK_WIN, DRAW, BYE, HALF_BYE, VALID_RESULTS,
    ACTIVE, PAUSED, WITHDRAWN, STATUSES,
    makeRng, buildPlayerStates, pairRound, computeStandings, addRankMovement,
    assignColors, rankingOrder,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else Object.assign(root, { Swiss: api });
})(typeof window !== "undefined" ? window : this);
