// The editor's library: VirtualDJ's tracks filtered and sorted like in VirtualDJ's browser. Pure functions only.

const DAY = 86400;
export const norm = p => String(p).replace(/\//g, "\\").trim().toLowerCase();

const fromFile = path => {
  const stem = String(path).replace(/\\/g, "/").split("/").pop().replace(/\.[^.]+$/, "");
  const i = stem.indexOf(" - ");
  return i > 0 ? { artist: stem.slice(0, i).trim(), title: stem.slice(i + 3).trim() } : { artist: "", title: stem };
};

// lower case without accents, so "pietro" finds "Piëtro" and "zolty" finds "Żółty"
const plain = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/ł/g, "l");

// view: all | added | played | noshow | list (with `list`: paths in the list's order)
export function filterTracks(tracks, { view = "all", list = null, q = "", now = Date.now() / 1000 } = {}) {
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
  const words = plain(q).split(/\s+/).filter(Boolean);
  if (words.length) rows = rows.filter(t => {
    const text = plain(`${t.artist} ${t.title} ${t.path}`);
    return words.every(w => text.includes(w));
  });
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
export const fmtLen = s => s > 0 ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "—";
