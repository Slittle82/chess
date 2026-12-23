/* Little-Chess — frontend. Vanilla JS, no dependencies. */
"use strict";

let state = { tournament: null };

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

const RESULTS = [
  { value: "1-0", label: "1-0" },
  { value: "0-1", label: "0-1" },
  { value: "1/2-1/2", label: "½-½" },
];

function fmtPts(v) { return v === Math.trunc(v) ? String(v) : v.toFixed(1); }

const ARROW_UP = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>';
const ARROW_DOWN = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14M19 12l-7 7-7-7"/></svg>';

/* Rank-movement indicator: m>0 up, m<0 down, m===0 same, null = no prior round. */
function movementCell(m) {
  if (m === null || m === undefined) return "";
  if (m > 0) return `<span class="move move-up" aria-label="up ${m}">${ARROW_UP}${m}</span>`;
  if (m < 0) return `<span class="move move-down" aria-label="down ${-m}">${ARROW_DOWN}${-m}</span>`;
  return '<span class="move move-same" aria-label="no change">–</span>';
}

function playerName(id) {
  const p = (state.players || []).find((p) => p.id === id);
  return p ? p.name : "?";
}

// ---------------------------------------------------------------- API

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

async function refresh() {
  state = await api("/api/state");
  renderAll();
}

async function action(path, body, okMessage) {
  try {
    const data = await api(path, { method: "POST", body: JSON.stringify(body || {}) });
    state = data;
    renderAll();
    renderWarnings(data.warnings || []);
    if (okMessage) toast(okMessage);
    return true;
  } catch (err) {
    toast(err.message, true);
    return false;
  }
}

// ---------------------------------------------------------------- feedback

let toastTimer;
function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.className = "show" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = ""; }, 4000);
}

function renderWarnings(warnings) {
  const area = $("#banner-area");
  area.innerHTML = warnings.map((w) => `
    <div class="banner banner-warn">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
      <span>${esc(w)}</span>
    </div>`).join("");
}

// ---------------------------------------------------------------- navigation

function show(view) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  $(`#view-${view}`).classList.add("active");
  document.querySelectorAll(".nav-btn").forEach((b) => {
    if (b.dataset.view === view) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  if (location.hash !== `#${view}`) history.replaceState(null, "", `#${view}`);
}

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.addEventListener("click", () => show(btn.dataset.view));
});

// ---------------------------------------------------------------- rendering

function renderAll() {
  renderSetup();
  renderPairings();
  renderResults();
  renderStandings();
  renderHistory();
  renderExport();
}

function kpis() {
  const t = state.tournament;
  const done = (state.rounds || []).filter((r) =>
    (state.games || []).filter((g) => g.round === r.number && g.black !== null)
      .every((g) => g.result)).length;
  const active = state.players.filter((p) => playerStatus(p) === "active").length;
  return `
    <div class="kpis">
      <div class="kpi"><div class="label">Tournament</div><div class="value" style="font-size:16px">${esc(t.name)}</div></div>
      <div class="kpi"><div class="label">Active players</div><div class="value">${active}${active !== state.players.length ? `<span class="of"> of ${state.players.length}</span>` : ""}</div></div>
      <div class="kpi"><div class="label">Current round</div><div class="value">${state.current_round} / ${t.num_rounds}</div></div>
      <div class="kpi"><div class="label">Completed rounds</div><div class="value">${done}</div></div>
      <div class="kpi"><div class="label">Remaining rounds</div><div class="value">${t.num_rounds - state.current_round}</div></div>
    </div>`;
}


const PLAYER_ENDPOINTS = {
  add: "/api/players", update: "/api/players/update",
  status: "/api/players/status", remove: "/api/players/delete",
};
/* Run a player mutation; resolves true on success (errors are toasted). */
function playerOp(op, body, okMessage) { return action(PLAYER_ENDPOINTS[op], body, okMessage); }

// ---- Players: edit names, late entries, pause / withdraw ----

const STATUS_LABEL = { active: "Active", paused: "Paused", withdrawn: "Withdrawn" };
let editingPlayerId = null;

function playerStatus(p) { return (p && p.status) || "active"; }

/* Small badge after a name for paused / withdrawn players (nothing if active). */
function statusBadge(status) {
  if (!status || status === "active") return "";
  return ` <span class="badge badge-${status} name-badge">${STATUS_LABEL[status]}</span>`;
}

function playerLabel(id) {
  const p = (state.players || []).find((x) => x.id === id);
  return p ? esc(p.name) + statusBadge(playerStatus(p)) : "?";
}

function hasGames(id) {
  // Half-point byes for missed rounds don't count: the player was never paired.
  return (state.games || []).some((g) =>
    (g.white === id || g.black === id) && g.result !== "HALF_BYE");
}

function playerRow(p, i) {
  const status = playerStatus(p);
  const badge = `<span class="badge badge-${status}">${STATUS_LABEL[status]}</span>`;
  if (p.id === editingPlayerId) {
    return `
      <tr>
        <td class="num">${i + 1}</td>
        <td><input type="text" class="input-inline" id="edit-name" value="${esc(p.name)}" maxlength="120" autocomplete="off" aria-label="Player name"></td>
        <td><input type="text" class="input-inline" id="edit-team" value="${esc(p.team || "")}" maxlength="120" autocomplete="off" aria-label="Team"></td>
        <td>${badge}</td>
        <td><div class="row-actions">
          <button type="button" class="btn btn-primary btn-sm" data-op="save" data-id="${p.id}">Save</button>
          <button type="button" class="btn btn-outline btn-sm" data-op="cancel" data-id="${p.id}">Cancel</button>
        </div></td>
      </tr>`;
  }
  const btn = (op, label, cls) => `<button type="button" class="btn ${cls || "btn-outline"} btn-sm"
      data-op="${op}" data-id="${p.id}" aria-label="${label} ${esc(p.name)}">${label}</button>`;
  const buttons = [btn("edit", "Edit")];
  if (status === "active") buttons.push(btn("pause", "Pause"), btn("withdraw", "Withdraw", "btn-danger"));
  if (status === "paused") buttons.push(btn("resume", "Resume"), btn("withdraw", "Withdraw", "btn-danger"));
  if (status === "withdrawn") buttons.push(btn("reinstate", "Reinstate"));
  if (!hasGames(p.id)) buttons.push(btn("remove", "Remove", "btn-danger"));
  return `
    <tr class="${status === "active" ? "" : "inactive"}">
      <td class="num">${i + 1}</td>
      <td>${esc(p.name)}</td>
      <td>${esc(p.team || "")}</td>
      <td>${badge}</td>
      <td><div class="row-actions">${buttons.join("")}</div></td>
    </tr>`;
}

function playersCard() {
  const t = state.tournament;
  const current = state.current_round;
  const joinNote = current >= t.num_rounds
    ? "All rounds have already been generated, so a player added now will not be paired."
    : current
      ? `Late entries are paired from round ${current + 1}.`
      : "New players are included when round 1 is generated.";
  return `
    <div class="card" id="players-card">
      <h2 style="margin-top:0">Players</h2>
      <p class="helper">Use <strong>Edit</strong> to fix a misspelt name or team.
        <strong>Pause</strong> sits a player out of the pairings (no game, no points) until you
        <strong>Resume</strong> them; <strong>Withdraw</strong> marks a player as having left the
        tournament. Results already played still count. Changes take effect when the next round is
        generated — if the player already has a game this round, enter its result as usual.</p>
      <table aria-label="Registered players">
        <thead><tr><th class="num">#</th><th>Player</th><th>Team</th><th>Status</th><th>Actions</th></tr></thead>
        <tbody>${state.players.map(playerRow).join("")}</tbody>
      </table>
      <h2>Add a player</h2>
      <form id="add-player-form" class="add-player" novalidate>
        <div>
          <label class="required" for="new-name">Name</label>
          <input type="text" id="new-name" maxlength="120" autocomplete="off">
        </div>
        <div>
          <label for="new-team">Team (optional)</label>
          <input type="text" id="new-team" maxlength="120" autocomplete="off">
        </div>
        <button type="submit" class="btn btn-primary">Add player</button>
      </form>
      ${current ? `
      <label class="check">
        <input type="checkbox" id="new-halfbyes" checked>
        Give a ½-point bye for each round already paired (${current === 1 ? "round 1" : `rounds 1–${current}`})
      </label>` : ""}
      <p class="helper">${joinNote}</p>
    </div>`;
}

function wirePlayersCard() {
  const card = $("#players-card");
  card.querySelectorAll("button[data-op]").forEach((btn) => {
    btn.addEventListener("click", () => onPlayerOp(btn.dataset.op, Number(btn.dataset.id)));
  });
  const nameInput = $("#edit-name");
  if (nameInput) {
    nameInput.focus();
    card.querySelectorAll("input.input-inline").forEach((input) => {
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); onPlayerOp("save", editingPlayerId); }
        if (e.key === "Escape") onPlayerOp("cancel", editingPlayerId);
      });
    });
  }
  $("#add-player-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("#new-name").value.trim();
    const box = $("#new-halfbyes");
    const halfByes = !!(box && box.checked);
    const missed = state.current_round;
    const msg = halfByes && missed
      ? `${name} added with ½-point byes for ${missed === 1 ? "round 1" : `rounds 1–${missed}`}.`
      : `${name} added.`;
    const ok = await playerOp("add",
      { name, team: $("#new-team").value, half_point_byes: halfByes }, msg);
    if (ok) $("#new-name").focus();
  });
}

async function onPlayerOp(op, id) {
  const p = state.players.find((x) => x.id === id);
  const who = p ? p.name : "Player";
  switch (op) {
    case "edit":
      editingPlayerId = id;
      renderSetup();
      return;
    case "cancel":
      editingPlayerId = null;
      renderSetup();
      return;
    case "save": {
      const body = { id, name: $("#edit-name").value, team: $("#edit-team").value };
      editingPlayerId = null;
      const ok = await playerOp("update", body, "Player details updated.");
      if (!ok) editingPlayerId = id; // keep the row open so the mistake can be fixed
      return;
    }
    case "pause":
      return playerOp("status", { id, status: "paused" },
        `${who} is paused and will sit out until resumed.`);
    case "resume":
      return playerOp("status", { id, status: "active" }, `${who} is back in the pairings.`);
    case "withdraw":
      if (!confirm(`Mark ${who} as withdrawn from the tournament? They will not be paired ` +
                   "again. Their results so far still count, and you can reinstate them later.")) return;
      return playerOp("status", { id, status: "withdrawn" }, `${who} has withdrawn.`);
    case "reinstate":
      return playerOp("status", { id, status: "active" }, `${who} reinstated.`);
    case "remove":
      if (!confirm(`Remove ${who} from the player list?`)) return;
      return playerOp("remove", { id }, `${who} removed.`);
  }
}

// ---- Setup ----

function renderSetup() {
  const el = $("#setup-content");
  if (state.tournament) {
    el.innerHTML = `
      ${kpis()}
      ${playersCard()}
      <div class="card">
        <h2 style="margin-top:0">Danger zone</h2>
        <p class="helper">Deleting the tournament permanently removes all rounds, results and standings.</p>
        <div class="actions">
          <button class="btn btn-danger" id="btn-delete">Delete tournament</button>
        </div>
      </div>`;
    wirePlayersCard();
    $("#btn-delete").addEventListener("click", async () => {
      if (!confirm("Delete the entire tournament? This cannot be undone.")) return;
      try {
        await api("/api/tournament", { method: "DELETE" });
        await refresh();
        toast("Tournament deleted.");
        show("setup");
      } catch (err) { toast(err.message, true); }
    });
    return;
  }

  el.innerHTML = `
    <div class="card">
      <form id="setup-form" novalidate>
        <label class="required" for="t-name">Tournament name</label>
        <input type="text" id="t-name" autocomplete="off" maxlength="120">
        <label class="required" for="t-rounds">Number of rounds</label>
        <input type="number" id="t-rounds" min="1" max="20" value="5" style="max-width:120px">
        <p class="helper">1–20 rounds (cannot exceed what the field size allows without rematches).</p>
        <label class="required" for="t-players">Competitors — one per line</label>
        <textarea id="t-players" spellcheck="false" placeholder="John Smith, Knights&#10;Sarah Jones, Bishops&#10;Mike Brown, Rooks&#10;David Wilson"></textarea>
        <p class="helper">2–500 players, one per line. Optionally add a team after a comma:
          <code>Player Name, Team</code>. Duplicate names are not allowed. <span id="player-count"></span></p>
        <div class="field-error" id="setup-error" role="alert"></div>
        <div class="actions">
          <button type="submit" class="btn btn-primary">Create tournament</button>
          <button type="button" class="btn btn-outline" id="btn-sample">Load sample tournament</button>
        </div>
      </form>
    </div>`;

  const counter = $("#player-count");
  // Parse "Player Name, Team" lines into {name, team}; team optional.
  const parsePlayers = () => $("#t-players").value.split("\n").map((line) => {
    const t = line.trim();
    if (!t) return null;
    const i = t.indexOf(",");
    return i === -1
      ? { name: t, team: "" }
      : { name: t.slice(0, i).trim(), team: t.slice(i + 1).trim() };
  }).filter((p) => p && p.name);
  $("#t-players").addEventListener("input", () => {
    counter.textContent = `Entered: ${parsePlayers().length}`;
  });

  $("#setup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("#setup-error").textContent = "";
    const ok = await actionSetup();
    if (ok) { toast("Tournament created."); show("pairings"); }
  });

  async function actionSetup() {
    try {
      const data = await api("/api/tournament", {
        method: "POST",
        body: JSON.stringify({
          name: $("#t-name").value,
          rounds: $("#t-rounds").value,
          players: parsePlayers(),
        }),
      });
      state = data;
      renderAll();
      return true;
    } catch (err) {
      $("#setup-error").textContent = err.message;
      return false;
    }
  }

  $("#btn-sample").addEventListener("click", async () => {
    const ok = await action("/api/sample", {}, "Sample tournament loaded.");
    if (ok) show("standings");
  });
}

/* One line per bye in a round: the pairing bye (1 point) and any ½-point
   byes given to late entries for rounds they missed. */
function byeNotes(games) {
  return games.filter((g) => g.black === null).map((g) => g.result === "HALF_BYE"
    ? `<p style="margin:10px 0 0"><span class="badge badge-bye">½ BYE</span>
        ${esc(playerName(g.white))} — ½ point (late entry, missed this round)</p>`
    : `<p style="margin:10px 0 0"><span class="badge badge-bye">BYE</span>
        ${esc(playerName(g.white))} — 1 point (no opponent this round)</p>`).join("");
}

// ---- Pairings ----

function pairingsTable(games, withResults) {
  const playable = games.filter((g) => g.black !== null);
  let html = `
    <table aria-label="Pairings">
      <thead><tr><th class="num">Board</th><th>White</th><th>Black</th><th>Result</th></tr></thead>
      <tbody>
        ${playable.map((g) => `
          <tr>
            <td class="num">${g.board}</td>
            <td>${playerLabel(g.white)}</td>
            <td>${playerLabel(g.black)}</td>
            <td>${g.result ? `<strong>${esc(g.result === "1/2-1/2" ? "½-½" : g.result)}</strong>`
                            : '<span class="badge badge-open">pending</span>'}</td>
          </tr>`).join("")}
      </tbody>
    </table>`;
  return html + byeNotes(games);
}

/* Players with no game this round: paused, withdrawn, or added after pairing. */
function sittingOut(games) {
  const paired = new Set(games.flatMap((g) => [g.white, g.black]));
  const out = (state.players || []).filter((p) => !paired.has(p.id));
  if (!out.length) return "";
  const why = (p) => playerStatus(p) === "active" ? "joins next round"
                                                  : STATUS_LABEL[playerStatus(p)].toLowerCase();
  return `<p class="helper" style="margin:10px 0 0">Not paired this round:
    ${out.map((p) => `${esc(p.name)} (${why(p)})`).join(", ")}</p>`;
}

function emptyState(message, cta) {
  return `
    <div class="card"><div class="empty">
      <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 21h8M9 18h6M10 18c0-3-2-4.5-2-8a4 4 0 0 1 8 0c0 3.5-2 5-2 8"/><path d="M12 3v2"/></svg>
      <p>${message}</p>${cta || ""}
    </div></div>`;
}

function renderPairings() {
  const el = $("#pairings-content");
  if (!state.tournament) {
    el.innerHTML = emptyState("No tournament yet. Create one on the Setup page.");
    $("#pairings-subtitle").textContent = "Current round pairings.";
    return;
  }
  const t = state.tournament;
  const current = state.current_round;

  if (!current) {
    el.innerHTML = `
      ${kpis()}
      ${emptyState("No rounds generated yet.",
        `<div class="actions" style="justify-content:center">
           <button class="btn btn-primary" id="btn-first-round">Generate round 1</button>
         </div>`)}`;
    $("#btn-first-round").addEventListener("click", () =>
      action("/api/rounds/next", {}, "Round 1 generated."));
    return;
  }

  $("#pairings-subtitle").textContent = `Round ${current} of ${t.num_rounds}`;
  const games = state.games.filter((g) => g.round === current);
  const canNext = state.current_complete && current < t.num_rounds;
  const finished = state.current_complete && current >= t.num_rounds;
  el.innerHTML = `
    ${kpis()}
    <div class="card">${pairingsTable(games)}${sittingOut(games)}</div>
    <div class="actions">
      <button class="btn btn-primary" id="btn-next-round" ${canNext ? "" : "disabled"}>
        Generate round ${Math.min(current + 1, t.num_rounds)}
      </button>
      ${finished ? '<span class="badge badge-done" style="align-self:center">Tournament complete</span>' : ""}
    </div>
    ${canNext ? "" : finished ? "" :
      '<p class="helper">Enter all results on the Results page to unlock the next round.</p>'}`;
  const btn = $("#btn-next-round");
  if (btn && canNext) {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      await action("/api/rounds/next", {}, `Round ${current + 1} generated.`);
    });
  }
}

// ---- Results ----

function resultButtons(game) {
  return `
    <div class="seg" role="group" aria-label="Result for board ${game.board}">
      ${RESULTS.map((r) => `
        <button type="button" data-game="${game.id}" data-result="${r.value}"
                aria-pressed="${game.result === r.value}">${r.label}</button>`).join("")}
    </div>`;
}

function renderResults() {
  const el = $("#results-content");
  if (!state.tournament) {
    el.innerHTML = emptyState("No tournament yet. Create one on the Setup page.");
    return;
  }
  if (!state.current_round) {
    el.innerHTML = emptyState("No rounds yet. Generate round 1 on the Pairings page.");
    return;
  }
  const current = state.current_round;
  const games = state.games.filter((g) => g.round === current && g.black !== null);
  const open = games.filter((g) => !g.result).length;

  el.innerHTML = `
    <div class="card">
      <h2 style="margin-top:0">Round ${current}
        ${open ? `<span class="badge badge-open">${open} result${open > 1 ? "s" : ""} pending</span>`
               : '<span class="badge badge-done">complete</span>'}</h2>
      <table aria-label="Result entry">
        <thead><tr><th class="num">Board</th><th>White</th><th>Black</th><th>Result</th></tr></thead>
        <tbody>
          ${games.map((g) => `
            <tr>
              <td class="num">${g.board}</td>
              <td>${playerLabel(g.white)}</td>
              <td>${playerLabel(g.black)}</td>
              <td>${resultButtons(g)}</td>
            </tr>`).join("")}
        </tbody>
      </table>
      ${byeNotes(state.games.filter((g) => g.round === current))}
      <p class="helper">Click a result to set it; click it again to clear. Results stay editable
        until the next round is generated.</p>
    </div>`;

  el.querySelectorAll(".seg button").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.game);
      const game = state.games.find((g) => g.id === id);
      const value = btn.dataset.result === game.result ? null : btn.dataset.result;
      action("/api/result", { game_id: id, result: value });
    });
  });
}

// ---- Standings ----

function standingsTable(rows) {
  return `
    <table aria-label="Standings">
      <thead><tr>
        <th class="num">Rank</th>
        <th class="num" title="Places moved since the previous round">+/−</th>
        <th>Player</th><th>Team</th><th class="num">Points</th>
        <th class="num">Wins</th><th class="num">Draws</th><th class="num">Losses</th>
        <th class="num" title="Pairing byes (1 point) plus ½-point byes for rounds missed by a late entry">Byes</th><th class="num" title="Sum of opponents' scores">Buchholz</th>
        <th class="num" title="Sonneborn-Berger">S-B</th>
      </tr></thead>
      <tbody>
        ${rows.map((s) => `
          <tr class="${s.rank <= 3 ? "top-rank" : ""}">
            <td class="num">${s.rank}</td>
            <td class="num">${movementCell(s.movement)}</td>
            <td>${esc(s.player)}${statusBadge(s.status)}</td>
            <td>${esc(s.team || "")}</td>
            <td class="num">${fmtPts(s.points)}</td>
            <td class="num">${s.wins}</td>
            <td class="num">${s.draws}</td>
            <td class="num">${s.losses}</td>
            <td class="num">${s.byes}</td>
            <td class="num">${fmtPts(s.buchholz)}</td>
            <td class="num">${fmtPts(s.sonneborn_berger)}</td>
          </tr>`).join("")}
      </tbody>
    </table>`;
}

function renderStandings() {
  const el = $("#standings-content");
  if (!state.tournament) {
    el.innerHTML = emptyState("No tournament yet. Create one on the Setup page.");
    return;
  }
  el.innerHTML = `${kpis()}<div class="card">${standingsTable(state.standings)}</div>`;
}

// ---- History ----

function renderHistory() {
  const el = $("#history-content");
  if (!state.tournament) {
    el.innerHTML = emptyState("No tournament yet. Create one on the Setup page.");
    return;
  }
  const rounds = state.rounds || [];
  if (!rounds.length) {
    el.innerHTML = emptyState("No rounds played yet.");
    return;
  }
  const current = state.current_round;
  el.innerHTML = rounds.map((r) => {
    const games = state.games.filter((g) => g.round === r.number && g.black !== null);
    const complete = games.every((g) => g.result);
    const isPast = r.number < current;
    return `
      <div class="card">
        <details class="round" ${r.number === current ? "open" : ""}>
          <summary>Round ${r.number}
            ${complete ? '<span class="badge badge-done">complete</span>'
                       : '<span class="badge badge-open">in progress</span>'}
          </summary>
          <table aria-label="Round ${r.number} results">
            <thead><tr><th class="num">Board</th><th>White</th><th>Black</th><th>Result</th></tr></thead>
            <tbody>
              ${games.map((g) => `
                <tr>
                  <td class="num">${g.board}</td>
                  <td>${esc(playerName(g.white))}</td>
                  <td>${esc(playerName(g.black))}</td>
                  <td>${isPast ? resultButtons(g)
                               : g.result ? esc(g.result === "1/2-1/2" ? "½-½" : g.result)
                                          : '<span class="badge badge-open">pending</span>'}</td>
                </tr>`).join("")}
            </tbody>
          </table>
          ${byeNotes(state.games.filter((g) => g.round === r.number))}
          ${isPast ? `
            <div class="actions">
              <button class="btn btn-danger btn-truncate" data-round="${r.number}">
                Regenerate rounds after round ${r.number}
              </button>
            </div>
            <p class="helper">Editing a past result recalculates standings instantly. If pairings
              after round ${r.number} should change too, regenerate them (their results will be
              deleted).</p>` : ""}
        </details>
      </div>`;
  }).join("");

  el.querySelectorAll(".seg button").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.game);
      const game = state.games.find((g) => g.id === id);
      const value = btn.dataset.result === game.result ? null : btn.dataset.result;
      action("/api/result", { game_id: id, result: value });
    });
  });

  el.querySelectorAll(".btn-truncate").forEach((btn) => {
    btn.addEventListener("click", () => {
      const after = Number(btn.dataset.round);
      if (!confirm(`Delete all rounds after round ${after} (including their results) and re-pair? This cannot be undone.`)) return;
      action("/api/rounds/truncate", { after }, "Later rounds deleted. Generate the next round from the Pairings page.");
    });
  });
}

// ---- Export ----

function renderExport() {
  const el = $("#export-content");
  if (!state.tournament) {
    el.innerHTML = emptyState("No tournament yet. Create one on the Setup page.");
    return;
  }
  const current = state.current_round;
  const roundOptions = (state.rounds || []).map((r) =>
    `<option value="${r.number}" ${r.number === current ? "selected" : ""}>Round ${r.number}</option>`).join("");
  el.innerHTML = `
    <div class="card">
      <h2 style="margin-top:0">Standings</h2>
      <div class="export-grid">
        <a class="btn btn-outline" href="/api/export/standings.csv" download>Standings — CSV</a>
        <a class="btn btn-outline" href="/api/export/standings.xlsx" download>Standings — Excel</a>
        <a class="btn btn-outline" href="/api/export/standings.pdf" download>Standings — PDF</a>
      </div>
    </div>
    <div class="card">
      <h2 style="margin-top:0">Pairings</h2>
      ${current ? `
        <label for="export-round">Round</label>
        <select id="export-round" style="font:inherit;padding:10px;border-radius:8px;border:1px solid #B6C6E3">
          ${roundOptions}
        </select>
        <div class="export-grid" style="margin-top:12px">
          <a class="btn btn-outline" id="exp-pair-csv" href="#" download>Pairings — CSV</a>
          <a class="btn btn-outline" id="exp-pair-pdf" href="#" download>Pairings — PDF</a>
        </div>` : '<p class="helper">Generate a round first.</p>'}
    </div>
    <div class="card">
      <h2 style="margin-top:0">Complete tournament</h2>
      <p class="helper">One ZIP file: tournament info (JSON), every round's pairings and results
        (CSV + PDF), and final standings (CSV, Excel, PDF).</p>
      <div class="actions">
        <a class="btn btn-accent" href="/api/export/tournament.zip" download>Download complete tournament (ZIP)</a>
      </div>
    </div>`;

  const sel = $("#export-round");
  if (sel) {
    const update = () => {
      $("#exp-pair-csv").href = `/api/export/pairings.csv?round=${sel.value}`;
      $("#exp-pair-pdf").href = `/api/export/pairings.pdf?round=${sel.value}`;
    };
    sel.addEventListener("change", update);
    update();
  }
}

// ---------------------------------------------------------------- boot

function renderConnectionHelp() {
  const openedAsFile = location.protocol === "file:";
  $("#banner-area").innerHTML = `
    <div class="banner banner-error">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
      <span>
        <strong>Cannot reach the tournament server.</strong><br>
        ${openedAsFile
          ? "This page was opened as a file. Start the app with <code>run.bat</code> (or <code>python app.py</code>) and use the address it prints — normally "
          : "This page is not being served by the app. Start the app with <code>run.bat</code> (or <code>python app.py</code>) and open "}
        <a href="http://127.0.0.1:8625/">http://127.0.0.1:8625/</a> in your browser.
        <button class="btn btn-outline" id="btn-retry" style="margin-left:10px;min-height:36px;padding:4px 12px">Retry</button>
      </span>
    </div>`;
  $("#btn-retry").addEventListener("click", async () => {
    try {
      await refresh();
      $("#banner-area").innerHTML = "";
      toast("Connected.");
    } catch {
      toast("Still no connection to the server.", true);
    }
  });
}

(async function init() {
  try {
    await refresh();
  } catch (err) {
    renderConnectionHelp();
  }
  const hash = location.hash.replace("#", "");
  const valid = ["setup", "pairings", "results", "standings", "history", "export"];
  show(valid.includes(hash) ? hash : state.tournament ? "pairings" : "setup");
})();
