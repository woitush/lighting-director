import { fmtShort } from "./timeline.js";
import { localPreview } from "./local-preview.js";

const STATUS = {
  queued: "W kolejce", working: "Przygotowuję", review: "Sprawdź przejście", ready: "Propozycja gotowa",
  saved: "Zapisany pokaz", missing: "Brak utworu", error: "Błąd", accepted: "Przyjęty", resolved: "Zakończony", skipped: "Pominięty",
};
const actionable = row => row.status === "ready" || row.status === "review";
const windowsOf = row => (row?.windows || []).filter(w => Number.isFinite(w.from_s) && w.to_s > w.from_s && w.end > w.start);

/** Review audio stays in this dialog. The server only supplies frames to the local 3D stage. */
export function playlistReview({ ask, applyFrame, beginPreview, endPreview, edit, onClose, blocked }) {
  const $ = id => document.getElementById(id);
  const dialog = $("playlistreview"), audio = $("reviewaudio"), list = $("reviewlist"), windowSelect = $("reviewwindow");
  let state = null, selected = null, windowIndex = 0, signature = "", rowsSignature = "";
  let refreshTimer, epoch = 0, acting = false;
  let processing = false, autoFollow = true;
  const selectedWindow = () => windowsOf(selected)[windowIndex];
  const playback = localPreview(audio, {
    frame: bar => `/editor/playlist-review/frame?${new URLSearchParams({ path: selected.path, version: selected.proposal?.version || "original", bar })}`,
    draw: applyFrame,
    failed: text => setText("reviewstatus", text), blocked,
    playing: on => {
      setText("reviewplay", on ? "Wstrzymaj" : "Odtwórz fragment");
      $("reviewplay").setAttribute("aria-pressed", String(on));
    },
    position: t => setText("reviewtime", fmtShort(t)),
  });

  function setText(id, text) {
    if ($(id).textContent !== text) $(id).textContent = text;
  }

  function select(row) {
    const key = row ? JSON.stringify([row.path, row.proposal?.version, row.windows]) : "";
    selected = row;
    if (key !== signature) {
      signature = key;
      windowIndex = 0;
      setText("reviewstatus", "");
      const windows = windowsOf(row);
      windowSelect.replaceChildren(...windows.map(w => new Option(w.drop_s == null
        ? `${fmtShort(w.from_s)}–${fmtShort(w.to_s)} · szukaj wejścia`
        : `${fmtShort(w.from_s)}–${fmtShort(w.to_s)} · drop ${fmtShort(w.drop_s)}`)));
      playback.set(windows[0], row ? audioUrl(row.path) : "");
    }
    $("reviewdetail").hidden = !row;
    for (const button of list.querySelectorAll("button")) button.setAttribute("aria-current", String(button.dataset.path === row?.path));
    if (!row) return;
    setText("reviewtrack", row.name);
    setText("reviewreason", [row.reason || STATUS[row.status], row.proposal?.note].filter(Boolean).join(" · "));
    setText("reviewbadge", `Podgląd 3D · ${row.name}`);
    const w = selectedWindow(), hasProposal = !!row.proposal?.version;
    $("reviewwindowlabel").hidden = !w;
    $("reviewplayer").hidden = !w;
    $("reviewaccept").hidden = !hasProposal;
    $("reviewedit").hidden = !w && !hasProposal;
    $("reviewskip").hidden = !actionable(row);
    setText("reviewedit", hasProposal ? "Przyjmij i edytuj" : "Edytuj");
    setText("reviewaccept", "Przyjmij i przejdź dalej");
  }

  function render() {
    const rows = state?.rows || [], showAll = $("reviewall").checked;
    const waiting = rows.filter(actionable);
    const shown = showAll ? rows : waiting;
    $("reviewalllabel").hidden = rows.length === waiting.length;
    setText("reviewtitle", state?.name || "Przegląd playlisty");
    setText("reviewprogress", state ? [state.running ? `Przygotowuję ${state.processed} z ${state.total}` : `Sprawdzono ${state.processed} z ${state.total}`,
      `${waiting.length} do przejrzenia`].join(" · ") : "Otwieram przegląd…");
    const nextSignature = JSON.stringify(shown.map(row => [row.path, row.name, row.status, row.reason]));
    if (nextSignature !== rowsSignature) {
      const focused = document.activeElement?.dataset.path;
      const scroll = list.scrollTop;
      list.replaceChildren(...shown.map(row => {
        const item = document.createElement("li"), button = document.createElement("button");
        const name = document.createElement("b"), status = document.createElement("span");
        button.dataset.path = row.path;
        name.textContent = row.name;
        status.textContent = STATUS[row.status] || row.reason;
        button.append(name, status);
        button.onclick = () => {
          if (acting) return;
          autoFollow = false;
          select(state.rows.find(current => current.path === row.path));
        };
        item.append(button);
        return item;
      }));
      if (focused) [...list.querySelectorAll("button")].find(button => button.dataset.path === focused)?.focus({ preventScroll: true });
      list.scrollTop = scroll;
      rowsSignature = nextSignature;
    }
    const current = shown.find(row => row.path === selected?.path);
    if (!acting) select(autoFollow ? (current && actionable(current) ? current : waiting[0] || shown[0]) : current);
  }

  function schedule(soon = false) {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(refresh, soon ? 0 : processing ? 850 : 3000);
  }

  async function refresh() {
    const mine = epoch;
    if (!dialog.open || acting) return;
    const response = await fetch("/editor/playlist-review/status", { signal: AbortSignal.timeout(10000) }).catch(() => null);
    const data = await response?.json().catch(() => null);
    if (!dialog.open || mine !== epoch || acting) return;
    if (response?.ok && data?.name === state?.name) {
      state = data;
      processing = data.running;
      render();
    } else if (data?.name && state?.name && data.name !== state.name) {
      setText("reviewprogress", "Otworzono przegląd innej playlisty. Wróć do biblioteki i wybierz swoją listę.");
      return;
    }
    schedule();
  }

  async function open(name, { resume = false } = {}) {
    if (dialog.open) return;
    if (state?.name !== name) state = null;
    signature = rowsSignature = "";
    selected = null;
    autoFollow = true;
    $("reviewall").checked = false;
    const mine = ++epoch;
    beginPreview();
    render();
    dialog.showModal();
    if (resume) {
      await refresh();
      return;
    }
    const { data, error } = await ask("/editor/playlist-review/start", { name });
    if (mine !== epoch || !dialog.open) return;
    if (error) return setText("reviewprogress", error);
    state = data;
    processing = data.running;
    render();
    schedule();
  }

  async function decision(action) {
    const row = selected, window = selectedWindow();
    if (!row || acting || action === "accept" && !row.proposal?.version) return;
    acting = true;
    playback.pause();
    playback.invalidate();
    $("reviewaccept").disabled = $("reviewedit").disabled = $("reviewskip").disabled = true;
    setText("reviewstatus", "");
    try {
      if (action === "skip") {
        const { data, error } = await ask("/editor/playlist-review/skip", { path: row.path, name: state.name });
        if (error) { setText("reviewstatus", error); return; }
        state = data;
      } else if (row.proposal?.version) {
        const { error } = await ask("/editor/proposal/accept", { path: row.path, version: row.proposal.version });
        if (error) { setText("reviewstatus", error); return; }
        state = { ...state, rows: state.rows.map(item => item.path === row.path ? { ...item, status: "accepted", proposal: null } : item) };
      }
      if (action === "edit") {
        dialog.close();
        await edit(row.path, window);
      } else {
        autoFollow = true;
        selected = null;
        setText("reviewstatus", "");
      }
    } finally {
      acting = false;
      $("reviewaccept").disabled = $("reviewedit").disabled = $("reviewskip").disabled = false;
      if (dialog.open) { render(); schedule(true); }
    }
  }

  const audioUrl = path => `/editor/audio?${new URLSearchParams({ path })}`;
  windowSelect.onchange = () => { windowIndex = windowSelect.selectedIndex; playback.set(selectedWindow(), audioUrl(selected.path)); };
  $("reviewall").onchange = render;
  $("reviewclose").onclick = () => dialog.close();
  $("reviewaccept").onclick = () => decision("accept");
  $("reviewedit").onclick = () => decision("edit");
  $("reviewskip").onclick = () => decision("skip");
  $("reviewplay").onclick = () => { if (!acting) playback.toggle(); };
  dialog.addEventListener("close", () => {
    epoch++;
    clearTimeout(refreshTimer);
    playback.set(null);
    endPreview();
    onClose(state?.name);
  });
  return { open, tick: () => { if (dialog.open && !acting) playback.tick($("reviewloop").checked); } };
}
