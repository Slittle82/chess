/* Browser exports: CSV, PDF, XLSX and a complete-tournament ZIP.

   Everything is generated client-side with no external libraries. The PDF
   and XLSX writers are ports of tournament/pdfgen.py and xlsxgen.py. The
   ZIP archive (used for .xlsx and the full export) is written in "stored"
   mode (no compression) with hand-computed CRC32, which keeps it valid in
   Excel and every unzip tool while needing no deflate implementation.
*/
(function (root) {
  "use strict";

  const enc = new TextEncoder();

  // ---- ZIP (stored mode) ---------------------------------------------------

  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      t[n] = c >>> 0;
    }
    return t;
  })();
  function crc32(bytes) {
    let c = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  }

  function toBytes(data) { return typeof data === "string" ? enc.encode(data) : data; }

  // entries: [{ name, data (string|Uint8Array) }]
  function makeZip(entries) {
    const files = entries.map((e) => ({ name: enc.encode(e.name), data: toBytes(e.data) }));
    const chunks = [];
    const central = [];
    let offset = 0;

    const u16 = (n) => new Uint8Array([n & 0xff, (n >>> 8) & 0xff]);
    const u32 = (n) => new Uint8Array([n & 0xff, (n >>> 8) & 0xff, (n >>> 16) & 0xff, (n >>> 24) & 0xff]);

    for (const f of files) {
      const crc = crc32(f.data);
      const size = f.data.length;
      const local = concat([
        u32(0x04034b50), u16(20), u16(0), u16(0), u16(0), u16(0),
        u32(crc), u32(size), u32(size), u16(f.name.length), u16(0),
        f.name, f.data,
      ]);
      chunks.push(local);
      central.push(concat([
        u32(0x02014b50), u16(20), u16(20), u16(0), u16(0), u16(0), u16(0),
        u32(crc), u32(size), u32(size),
        u16(f.name.length), u16(0), u16(0), u16(0), u16(0), u32(0),
        u32(offset), f.name,
      ]));
      offset += local.length;
    }
    const centralStart = offset;
    let centralSize = 0;
    for (const c of central) centralSize += c.length;
    const eocd = concat([
      u32(0x06054b50), u16(0), u16(0), u16(files.length), u16(files.length),
      u32(centralSize), u32(centralStart), u16(0),
    ]);
    return concat([...chunks, ...central, eocd]);
  }

  function concat(parts) {
    let len = 0;
    for (const p of parts) len += p.length;
    const out = new Uint8Array(len);
    let o = 0;
    for (const p of parts) { out.set(p, o); o += p.length; }
    return out;
  }

  // ---- XLSX (port of xlsxgen.py) ------------------------------------------

  function colLetter(idx) {
    let out = "";
    while (idx) { const r = (idx - 1) % 26; out = String.fromCharCode(65 + r) + out; idx = (idx - r - 1) / 26; }
    return out;
  }
  function xmlEsc(s) {
    return String(s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" }[c]));
  }
  function cellXml(col, row, value) {
    const ref = colLetter(col) + row;
    if (typeof value === "number" && Number.isFinite(value)) return `<c r="${ref}"><v>${value}</v></c>`;
    return `<c r="${ref}" t="inlineStr"><is><t xml:space="preserve">${xmlEsc(value)}</t></is></c>`;
  }
  function sheetXml(rows) {
    const body = rows.map((row, r) =>
      `<row r="${r + 1}">` +
      row.map((v, c) => (v === null || v === undefined ? "" : cellXml(c + 1, r + 1, v))).join("") +
      "</row>").join("");
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
      `<sheetData>${body}</sheetData></worksheet>`;
  }
  function makeXlsx(sheets) {
    const overrides = sheets.map((_, i) =>
      `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join("");
    const contentTypes = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="xml" ContentType="application/xml"/>' +
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
      overrides + "</Types>";
    const rootRels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>';
    const sheetEntries = sheets.map(([name], i) =>
      `<sheet name="${xmlEsc(name.slice(0, 31))}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join("");
    const workbook = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' +
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
      `<sheets>${sheetEntries}</sheets></workbook>`;
    const wbRels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      sheets.map((_, i) =>
        `<Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join("") +
      "</Relationships>";
    const entries = [
      { name: "[Content_Types].xml", data: contentTypes },
      { name: "_rels/.rels", data: rootRels },
      { name: "xl/workbook.xml", data: workbook },
      { name: "xl/_rels/workbook.xml.rels", data: wbRels },
    ];
    sheets.forEach(([, rows], i) => entries.push({ name: `xl/worksheets/sheet${i + 1}.xml`, data: sheetXml(rows) }));
    return makeZip(entries);
  }

  // ---- PDF (port of pdfgen.py) --------------------------------------------

  const PAGE_W = 595, PAGE_H = 842, MARGIN = 50, LINE_H = 16;
  function pdfEsc(s) {
    let out = "";
    for (const ch of String(s).replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)")) {
      out += ch.charCodeAt(0) > 255 ? "?" : ch;
    }
    return out;
  }
  function latin1Bytes(str) {
    const out = new Uint8Array(str.length);
    for (let i = 0; i < str.length; i++) out[i] = str.charCodeAt(i) & 0xff;
    return out;
  }
  function tablePdf(title, subtitle, headers, rows, colWidths) {
    const usable = PAGE_W - 2 * MARGIN;
    const total = colWidths.reduce((a, b) => a + b, 0);
    const xs = [MARGIN];
    for (let i = 0; i < colWidths.length - 1; i++) xs.push(xs[xs.length - 1] + usable * colWidths[i] / total);
    const rowsPerPage = Math.floor((PAGE_H - 2 * MARGIN - 70) / LINE_H);
    const chunks = [];
    for (let i = 0; i < rows.length; i += rowsPerPage) chunks.push(rows.slice(i, i + rowsPerPage));
    if (!chunks.length) chunks.push([]);

    const pageStreams = chunks.map((chunk, pi) => {
      const ops = [];
      const text = (x, y, s, size, bold) =>
        ops.push(`BT /${bold ? "F2" : "F1"} ${size} Tf ${x.toFixed(1)} ${y.toFixed(1)} Td (${pdfEsc(s)}) Tj ET`);
      let y = PAGE_H - MARGIN;
      text(MARGIN, y, title, 16, true); y -= 18;
      if (subtitle) { text(MARGIN, y, subtitle, 10, false); y -= 14; }
      y -= 8;
      headers.forEach((h, i) => text(xs[i], y, h, 10, true));
      ops.push(`0.5 w ${MARGIN} ${(y - 4).toFixed(1)} m ${PAGE_W - MARGIN} ${(y - 4).toFixed(1)} l S`);
      y -= LINE_H;
      for (const row of chunk) { row.forEach((cell, i) => text(xs[i], y, String(cell), 10, false)); y -= LINE_H; }
      text(PAGE_W - MARGIN - 60, MARGIN / 2, `Page ${pi + 1} of ${chunks.length}`, 8, false);
      return ops.join("\n");
    });

    // Assemble PDF objects.
    const objects = {};
    objects[3] = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>";
    objects[4] = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>";
    const pageIds = [];
    let nextId = 5;
    const streamObjs = {};
    for (const stream of pageStreams) {
      const pageId = nextId, contentId = nextId + 1; nextId += 2;
      pageIds.push(pageId);
      streamObjs[contentId] = stream;
      objects[pageId] = `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PAGE_W} ${PAGE_H}] ` +
        `/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${contentId} 0 R >>`;
    }
    const kids = pageIds.map((id) => `${id} 0 R`).join(" ");
    objects[1] = "<< /Type /Catalog /Pages 2 0 R >>";
    objects[2] = `<< /Type /Pages /Kids [${kids}] /Count ${pageIds.length} >>`;

    const parts = [latin1Bytes("%PDF-1.4\n")];
    let pos = parts[0].length;
    const offsets = {};
    const allIds = Object.keys(objects).map(Number).concat(Object.keys(streamObjs).map(Number)).sort((a, b) => a - b);
    for (const oid of allIds) {
      offsets[oid] = pos;
      let body;
      if (streamObjs[oid] !== undefined) {
        const s = streamObjs[oid];
        const sBytes = latin1Bytes(s);
        body = latin1Bytes(`${oid} 0 obj\n<< /Length ${sBytes.length} >>\nstream\n`);
        body = concat([body, sBytes, latin1Bytes("\nendstream\nendobj\n")]);
      } else {
        body = latin1Bytes(`${oid} 0 obj\n${objects[oid]}\nendobj\n`);
      }
      parts.push(body); pos += body.length;
    }
    const xrefPos = pos;
    const count = Math.max(...allIds) + 1;
    let xref = `xref\n0 ${count}\n0000000000 65535 f \n`;
    for (let oid = 1; oid < count; oid++) {
      xref += `${String(offsets[oid] || 0).padStart(10, "0")} 00000 n \n`;
    }
    xref += `trailer\n<< /Size ${count} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF`;
    parts.push(latin1Bytes(xref));
    return concat(parts);
  }

  // ---- report builders (mirror exports.py) --------------------------------

  const STANDINGS_HEADERS = ["Rank", "Player", "Team", "Points", "Wins", "Draws", "Losses", "Byes", "Buchholz", "Sonneborn-Berger"];
  const PAIRING_HEADERS = ["Board", "White", "Black", "Result"];

  function fmtPts(v) { return v === Math.trunc(v) ? String(v) : String(v); }
  function standingsRows(s) {
    return s.map((r) => [r.rank, r.player, r.team || "", r.points, r.wins, r.draws, r.losses, r.byes, r.buchholz, r.sonneborn_berger]);
  }
  function pairingRows(games, names) {
    return games.map((g) => g.black === null
      ? ["—", names[g.white], "BYE", g.result === "HALF_BYE" ? "½ (late entry)" : "1-0 (bye)"]
      : [g.board, names[g.white], names[g.black], g.result || ""]);
  }
  function csv(headers, rows) {
    const escCell = (c) => {
      const s = String(c);
      return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    const lines = [headers.map(escCell).join(",")];
    for (const row of rows) lines.push(row.map(escCell).join(","));
    return "﻿" + lines.join("\r\n") + "\r\n";
  }

  function standingsCsv(s) { return csv(STANDINGS_HEADERS, standingsRows(s)); }
  function standingsXlsx(s) { return makeXlsx([["Standings", [STANDINGS_HEADERS, ...standingsRows(s)]]]); }
  function standingsPdf(name, subtitle, s) {
    const rows = s.map((r) => [String(r.rank), r.player, r.team || "", fmtPts(r.points), String(r.wins),
      String(r.draws), String(r.losses), String(r.byes), fmtPts(r.buchholz), fmtPts(r.sonneborn_berger)]);
    return tablePdf(`${name} - Standings`, subtitle, STANDINGS_HEADERS, rows,
      [1.0, 3.6, 2.6, 1.3, 1.0, 1.1, 1.2, 1.0, 1.6, 2.0]);
  }
  function pairingsCsv(games, names) { return csv(PAIRING_HEADERS, pairingRows(games, names)); }
  function pairingsPdf(name, roundNo, games, names) {
    const rows = pairingRows(games, names).map((r) => r.map(String));
    return tablePdf(`${name} - Round ${roundNo} Pairings`, "", PAIRING_HEADERS, rows, [1.0, 4.0, 4.0, 2.0]);
  }

  function tournamentZip(store, standings) {
    const names = {};
    store.players.forEach((p) => { names[p.id] = p.name; });
    const rounds = store.rounds.slice().sort((a, b) => a.number - b.number);
    const byRound = {};
    rounds.forEach((r) => {
      byRound[r.number] = store.games
        .filter((g) => g.round === r.number)
        .sort((a, b) => (a.board === null) - (b.board === null) || (a.board - b.board));
    });
    const info = {
      name: store.tournament.name,
      rounds_planned: store.tournament.num_rounds,
      rounds_generated: rounds.length,
      created_at: store.tournament.created_at,
      players: store.players.map((p) => ({
        name: p.name, team: p.team || "", status: p.status || "active",
      })),
      results: {},
      final_standings: standings,
    };
    rounds.forEach((r) => {
      info.results[`round_${r.number}`] = byRound[r.number].map((g) => ({
        board: g.board, white: names[g.white],
        black: g.black ? names[g.black] : null, result: g.result,
      }));
    });
    const entries = [
      { name: "tournament.json", data: JSON.stringify(info, null, 2) },
      { name: "standings.csv", data: standingsCsv(standings) },
      { name: "standings.xlsx", data: standingsXlsx(standings) },
      { name: "standings.pdf", data: standingsPdf(store.tournament.name, "Final standings", standings) },
    ];
    rounds.forEach((r) => {
      const nn = String(r.number).padStart(2, "0");
      entries.push({ name: `rounds/round_${nn}_pairings.csv`, data: pairingsCsv(byRound[r.number], names) });
      entries.push({ name: `rounds/round_${nn}_pairings.pdf`, data: pairingsPdf(store.tournament.name, r.number, byRound[r.number], names) });
    });
    return makeZip(entries);
  }

  // ---- download trigger ----------------------------------------------------

  function download(filename, data, mime) {
    const blob = new Blob([data], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function safeName(name) {
    return (name || "tournament").replace(/[^\w\- ]/g, "").trim().replace(/ /g, "_") || "tournament";
  }

  root.Exports = {
    standingsCsv, standingsXlsx, standingsPdf,
    pairingsCsv, pairingsPdf, tournamentZip,
    download, safeName,
  };
})(window);
