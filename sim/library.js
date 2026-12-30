// The editor's library: VirtualDJ's tracks filtered and sorted like in VirtualDJ's browser. Pure functions only.

const DAY = 86400;
export const norm = p => String(p).replace(/\//g, "\\").trim().toLowerCase();

const fromFile = path => {
  const stem = String(path).replace(/\\/g, "/").split("/").pop().replace(/\.[^.]+$/, "");
  const i = stem.indexOf(" - ");
  return i > 0 ? { artist: stem.slice(0, i).trim(), title: stem.slice(i + 3).trim() } : { artist: "", title: stem };
};

// lower case without accents and signs, so "pietro" finds "Piëtro", "zolty" finds "Żółty" and "dont" finds "Don't"
const plain = s => s.normalize("NFD").replace(/[\u0300-\u036f'’`]/g, "").toLowerCase().replace(/ł/g, "l").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
const texts = new WeakMap();                 // track -> its text for searching, made once
const textOf = t => {
  if (!texts.has(t)) texts.set(t, plain([t.artist, t.title, t.genre, t.year, t.path].filter(Boolean).join(" ")));
  return texts.get(t);
};

/** The same rows, the best matches first: the very words as typed, then words from their beginning, then the rest. */
export function bestFirst(rows, q) {
  const phrase = plain(q), words = phrase.split(" ").filter(Boolean);
  if (!words.length) return rows;
  const worth = t => {
    const text = ` ${plain(`${t.artist || ""} ${t.title || ""}`)} `;
    return text.includes(` ${phrase} `) ? 0 : text.includes(` ${phrase}`) ? 1 : words.every(w => text.includes(` ${w}`)) ? 2 : 3;
  };
  return rows.map(t => [worth(t), t]).sort((a, b) => a[0] - b[0]).map(([, t]) => t);
}

/** The last sessions as one list: the newest first, every track once. */
export function together(sessions) {
  const seen = new Set();
  return sessions.flatMap(s => s.paths.slice().reverse()).filter(p => !seen.has(norm(p)) && seen.add(norm(p)));
}

// view: all | added | played | noshow | gone (its file is not on the disk) | list (with `list`: paths in the list's order)
export function filterTracks(everything, { view = "all", list = null, q = "", now = Date.now() / 1000 } = {}) {
  const tracks = view === "list" ? everything : everything.filter(t => !!t.gone === (view === "gone"));
  let rows;
  if (view === "list") {
    const byPath = new Map(tracks.map(t => [norm(t.path), t]));
    rows = (list || []).map(p => byPath.get(norm(p)) || { path: p, ...fromFile(p), missing: true });
  } else if (view === "added") {
    rows = tracks.filter(t => t.first_seen && t.first_seen >= now - 30 * DAY).sort((a, b) => b.first_seen - a.first_seen);
  } else if (view === "played") {
    rows = tracks.filter(t => t.play_count > 0 && t.last_play).sort((a, b) => b.last_play - a.last_play);
  } else if (view === "noshow") {
    rows = tracks.filter(t => t.show === "wygenerowany" || t.show === "brak");
  } else rows = tracks.slice();
  const words = plain(q).split(" ").filter(Boolean);
  if (words.length) rows = rows.filter(t => words.every(w => textOf(t).includes(w)));
  return rows;
}

// dir 1 ascending, -1 descending; empty values always last
export function sortTracks(tracks, column, dir = 1) {
  const empty = v => v === null || v === undefined || v === "";
  return tracks.slice().sort((a, b) => {
    const x = a[column], y = b[column];
    if (empty(x) || empty(y)) return empty(x) - empty(y);
    if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
    return String(x).localeCompare(String(y), "pl", { sensitivity: "base" }) * dir;
  });
}

export const fmtDate = unix => {
  if (!unix) return "—";
  const d = new Date(unix * 1000);
  return `${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}.${d.getFullYear()}`;
};
export const fmtEdited = unix => {
  if (!Number.isFinite(unix)) return "—";
  const d = new Date(unix * 1000);
  return `${fmtDate(unix)} ${d.toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit" })}`;
};
export const fmtLen = s => s > 0 ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "—";
