"""Prepare proposals for a VirtualDJ playlist, then review the important bits in Edycja."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
import math
from threading import Lock, Thread

from . import audio, beats
from .analysis import Section, _manual_path, heard_sections, load_sections
from .generate import generate
from .mixer import GROUPS
from .proposals import Library
from .show import Item, Show, load_show
from .vdj_db import _norm


UNFINISHED = {"queued", "working"}
PRIORITY = {"review": 0, "ready": 1, "working": 2, "queued": 2}


def _window(grid, end, at, source, confidence, *, drop=None) -> dict:
    # Keep a sample short even for a slow or wrongly halved VirtualDJ grid.
    start = max(1.0, at - min(8.0, 12.0 / grid.seconds_per_bar))
    stop = min(end, at + min(4.0, 6.0 / grid.seconds_per_bar))
    seconds = lambda b: round(max(0.0, grid.seconds_at(b)), 3)
    return {"start": round(start, 5), "end": round(stop, 5), "drop": drop,
            "from_s": seconds(start), "to_s": seconds(stop), "drop_s": seconds(drop) if drop is not None else None,
            "source": source, "confidence": confidence}


def windows_for(grid, sections: list[Section], *, energy: dict | None = None) -> list[dict]:
    end = max((s.end_bar for s in sections), default=1)
    if end <= 1:
        return []
    drops = [_window(grid, end, s.start_bar, s.source, s.confidence, drop=s.start_bar)
             for s in sections if s.kind == "drop"]
    if drops:
        return drops
    at = (1 + end) / 2
    if energy and len(low := audio.per_bar(energy)) >= 8:
        candidates = range(4, min(len(low) - 2, math.ceil(end) - 1))

        def jump(index):
            return (sum(low[index:index + 3]) - sum(low[index - 3:index])) / 3

        best = max(candidates, key=jump, default=None)
        if best is not None and jump(best) >= 0.25:
            at = best + 1
    return [_window(grid, end, at, "guess", 0.0)]


def _sections(library: Library, path: str, track) -> tuple[list[Section], dict | None]:
    if _manual_path(library.analysis_dir, path).is_file():
        return load_sections(library.analysis_dir, path, track), None
    energy = audio.load_energy(library.analysis_dir, track)
    uncertain = not track.breaks or any(end is None for _, end in track.breaks)
    if energy is None and uncertain:
        energy = audio.compute_energy(library.analysis_dir, track, persist=False)
    parts = load_sections(library.analysis_dir, path, track, energy)
    if uncertain and energy is not None and not any(s.kind == "drop" for s in parts):
        parts = heard_sections(track, energy) or parts
    if any(end is None for _, end in track.breaks):
        # A guessed end of a VirtualDJ break still needs an ear. Keep exact markers at normal confidence.
        marker_bars = [track.grid.bar_at(end) for _, end in track.breaks if end is not None]
        parts = [replace(s, confidence=0.4) if s.kind == "drop" and s.source == "vdj"
                 and not any(abs(s.start_bar - marker) <= 2 for marker in marker_bars) else s for s in parts]
    return parts, energy


def _transition(show: Show, sections: list[Section]) -> Show | None:
    """Use contrast to set up the existing drop, keeping everything outside its build."""
    fades = []
    for previous, drop in zip([None, *sections], sections):
        if drop.kind != "drop" or drop.start_bar <= 1 or drop.confidence < 0.5:
            continue
        end = drop.start_bar
        start = max(previous.start_bar if previous is not None else 1, end - 4.0)
        if end - start < 0.75:
            continue
        breath = end - 0.25
        params = {"groups": list(GROUPS), "home": False, "label": "Przegląd playlisty"}
        fades += [Item("auto", "fade", start, breath, params | {"from": 0.58, "to": 0.93}),
                  Item("auto", "fade", breath, end, params | {"from": 0.08, "to": 0.08})]
    return replace(show, items=show.items + fades) if fades else None


def _title(path: str) -> str:
    return Path(path.replace("\\", "/")).stem


def _result(row: dict, status: str, reason: str, *, proposal=None, windows=()) -> dict:
    return row | {"status": status, "reason": reason, "proposal": proposal, "windows": list(windows)}


def _ready(row: dict, proposal: dict | None, windows: list[dict]) -> dict:
    if not any(w["drop"] is not None for w in windows):
        return _result(row, "review", "Brak rozpoznanego dropu. Sprawdź wskazany fragment.", proposal=proposal, windows=windows)
    if any(w["confidence"] < 0.7 for w in windows):
        return _result(row, "review", "Początek dropu wymaga odsłuchu.", proposal=proposal, windows=windows)
    if proposal is None:
        return _result(row, "review", "Jest znacznik dropu. Sprawdź wejście w Edycji.", windows=windows)
    return _result(row, "ready", "Propozycja czeka na odsłuch.", proposal=proposal, windows=windows)


def _pending(row: dict, library: Library) -> dict | None:
    found = library.review_proposal(row["path"])
    if found is None:
        return None
    show, proposal = found
    windows = (proposal.get("review") or {}).get("windows")
    if not windows:
        # External agent proposals do not record how the drop markers were found.
        sections = [Section(s["kind"], s["start_bar"], s["end_bar"], 0.5, "proposal")
                    for s in show.track.get("sections", [])]
        windows = windows_for(show.grid, sections)
    return _ready(row, proposal, windows)


def _saved(row: dict, filename: Path) -> dict:
    show = load_show(filename)
    parts = [Section(s["kind"], s["start_bar"], s["end_bar"], 0.5, "saved")
             for s in show.track.get("sections", [])]
    if not parts and show.items:
        parts = [Section("groove", 1, max(i.end_bar for i in show.items), 0.0, "saved")]
    return _result(row, "saved", "Pokaz jest już zapisany.", windows=windows_for(show.grid, parts))


def _prepare(row: dict, library: Library, style, publish_lock) -> dict:
    path = row["path"]
    track = library.tracks.get(_norm(path))
    if track is None:
        return _result(row, "missing", "Brak siatki rytmu w VirtualDJ.")
    if not Path(path).is_file():
        return _result(row, "missing", "Brak pliku audio.")
    if pending := _pending(row, library):
        return pending
    saved = library._saved(path)
    if saved.is_file():
        return _saved(row, saved)
    sections, energy = _sections(library, path, track)
    windows = windows_for(track.grid, sections, energy=energy)
    if not any(w["drop"] is not None for w in windows):
        return _ready(row, None, windows)
    show = generate(path, sections, track.grid, library.rig, library.bank, style)
    if events := beats.load(library.analysis_dir, path, track.grid):
        show.track |= {"sense": beats.DEFAULT, "beats": events, "auto_strobe_music": True}
    from .dynamics import plan
    plan(show, library.rig)
    candidate = _transition(show, sections)
    if candidate is None:
        return _ready(row, None, windows)
    proposal = library.save_review_proposal(path, candidate, {"windows": windows}, publish_lock)
    if proposal is not None:
        return _ready(row, proposal, windows)
    if pending := _pending(row, library):
        return pending
    if saved.is_file():
        return _saved(row, saved)
    return _ready(row, None, windows)


class PlaylistReview:
    """One background queue per editor. Drafts on disk survive both this queue and app restarts."""

    def __init__(self):
        self.lock = Lock()
        self.name = ""
        self.running = False
        self.rows: dict[str, dict] = {}

    def start(self, name: str, paths: Iterable[str], library: Library, *, style=None, publish_lock=None) -> dict:
        candidates = {}
        for value in paths:
            track = library.tracks.get(_norm(value))
            path = track.path if track is not None and track.path else value
            candidates.setdefault(_norm(path), _result({"path": path, "name": _title(path)}, "queued", "W kolejce."))
        with self.lock:
            if self.running:
                if self.name != name:
                    raise ValueError(f"Trwa przegląd playlisty „{self.name}”. Poczekaj na wynik.")
                return self._status()
            self.name, self.rows = name, candidates
            self.running = bool(candidates)
            if candidates:
                Thread(target=self._work, args=(library, style, publish_lock), name="przeglad-playlisty", daemon=True).start()
            return self._status()

    def _work(self, library: Library, style, publish_lock) -> None:
        try:
            for key, row in self.rows.copy().items():
                with self.lock:
                    if self.rows[key]["status"] != "queued":
                        continue
                    self.rows[key] = _result(row, "working", "Przygotowuję podgląd.")
                try:
                    result = _prepare(row, library, style, publish_lock)
                except Exception as error:  # an unreadable draft or track must not hold up the whole list
                    result = _result(row, "error", f"Nie udało się przygotować podglądu: {error}")
                with self.lock:
                    if self.rows[key]["status"] == "working":
                        self.rows[key] = result
        finally:
            with self.lock:
                self.running = False

    def status(self) -> dict:
        with self.lock:
            return self._status()

    def _status(self) -> dict:
        rows = sorted(self.rows.values(), key=lambda row: PRIORITY.get(row["status"], 3))
        return {"name": self.name, "running": self.running, "total": len(rows),
                "processed": sum(row["status"] not in UNFINISHED for row in rows), "rows": rows}

    def resolved(self, path: str, accepted: bool) -> None:
        key = _norm(path)
        with self.lock:
            if (row := self.rows.get(key)) is not None:
                status, reason = ("accepted", "Pokaz przyjęty.") if accepted else ("resolved", "Propozycja odrzucona.")
                self.rows[key] = _result(row, status, reason)

    def skip(self, name: str, path: str) -> dict:
        """Set aside a transition for this pass. Its draft remains available for another pass."""
        with self.lock:
            row = self.rows.get(_norm(path)) if name == self.name else None
            if row is None or row["status"] not in ("ready", "review"):
                raise ValueError("ten utwór nie czeka na decyzję w tej playliście")
            self.rows[_norm(path)] = row | {"status": "skipped", "reason": "Pominięty w tym przeglądzie."}
            return self._status()
