"""Director's editor: record passes over a track's show, lane by lane.

A show has the generated "auto" layer and your passes on the "reczne" layer.
Each pass sits on a lane (Rec 1 heads, Rec 2 colours, Rec 3 accents) and owns
only its parameters: the colour lane changes colour, the head lane changes
position, so the automatic show keeps the rest. Times are bars of the track.

Keys: tap keys (heads, colours) last until the next tap on the lane or the end
of the pass; hold keys (accents) last while held. Overdub adds, replace clears
the lane under what you record, punch-in records only inside a bar range.
Every change is saved at once and can be undone. Safety rules (strobe length
and gaps) are checked on every recorded item.
"""

from __future__ import annotations

import json
import copy
import math
import os
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .analysis import KINDS, Section, _manual_path, check_sections, save_manual, track_slug
from .effects import COBS, PARS
from .engine import CONTRAST
from .fragments import begin_later, load as load_fragment
from .home_show import GROUPS as HOME_GROUPS, LOOKS, plan as home_plan, problem as home_problem
from .generate import part_params, put_block, remake, styles
from .mixer import GROUPS as LAMP_GROUPS
from .palettes import PALETTES
from .settings import FOGS, LASERS, NAMES
from .show import FOG_MAX_SECONDS, LASER_MAX_BARS, STROBE_HOLD_SECONDS, Item, Show, by_agent, own_strobe, patient, save_show, validate

DEFAULT_LANES = [{"name": "Rec 1", "group": "heads"}, {"name": "Rec 2", "group": "colors"},
                 {"name": "Rec 3", "group": "accents"}, {"name": "Rec 4", "group": "par_colors"},
                 {"name": "Laser", "group": "lasers"},
                 {"name": "UV i dym", "group": "fx"},
                 {"name": "Dom", "group": "home"},          # Hue, Govee and the strips (home_show.py): no keys
                 {"name": "Jasność", "group": "fade"}]      # par_colors: keys 1-8, colors: the heads' (A-K); fade: no keys
MIN_LENGTH = 1 / 16           # a tapped key records at least this much
UV_MAX_BARS = 32           # UV may stay on for a whole break
HOLD_MAX_BARS = 4          # a held accent (flash, blackout) lasts at most this long
UNDO_DEPTH = 50


def _move(label, position, motion="stop", cycle=2, size="medium", phase="together"):
    return {"group": "heads", "kind": "latch", "effect": "move", "label": label, "only": ["target"],
            "params": {"position": position, "motion": motion, "cycle": cycle, "step": False, "phase": phase,
                       "size": size, "level": 0.9, "color": "#ffffff"}}


def _palette(name, target):
    """A colour key: only the colour of one group of lamps (pars: keys 1-8, heads: keys A-K)."""
    return {"group": "par_colors" if target == "pars" else "colors", "kind": "latch", "effect": "palette",
            "label": name, "only": ["color"], "params": PALETTES[name] | {"palette": name, "target": target}}


MAX_FADER_PARTS = 5000        # of one group in one recording: a hand that never rests for ten minutes makes about 3000
MIN_BARS = 1 / 64             # the shortest block (the timeline's MIN_ITEM)
TOO_THIN = "blok trwa co najmniej 1/64 taktu"
EARLY_BARS = 1 / 8              # a key pressed this little before a bar line belongs to that bar (copying)

ACTIONS = {
    "q": _move("CENTER + CIRCLE", "center", "circle"),
    "w": _move("WACHLARZ + FALA", "fan", "wave", size="large"),
    "e": _move("CROSSED + SKAN POZ.", "crossed", "pan", cycle=1),
    "r": _move("UP + SKAN PION", "up", "tilt"),
    "t": _move("DJ", "dj"),
    "y": _move("DOWN + ÓSEMKA", "down", "eight"),
    "u": _move("LEWO + SKAN POZ.", "left", "pan", cycle=1),
    "i": _move("PRAWO + SKAN POZ.", "right", "pan", cycle=1),
    **{key: _palette(name, "pars") for key, name in zip("12345678", PALETTES)},
    **{key: _palette(name, "heads") for key, name in zip("asdfghjk", PALETTES)},
    "z": {"group": "accents", "kind": "hold", "effect": "hit", "label": "błysk COB",
          "params": {"fixtures": list(COBS), "color": "#ffffff", "level": 1.0}},
    "x": {"group": "accents", "kind": "hold", "effect": "hit", "label": "PAR-y na biało",
          "params": {"fixtures": list(PARS), "color": "#ffffff", "level": 1.0}},
    "c": {"group": "accents", "kind": "hold", "effect": "strobe", "label": "strobo",
          "params": {"fixtures": [*PARS, *COBS], "hz": 10.0, "color": "#ffffff", "level": 1.0}},
    "v": {"group": "accents", "kind": "hold", "effect": "blackout", "label": "blackout", "params": {}},
    # A real laser plays only the setting approved at the lamps (engine.to_dmx, safety.guard); without one it stays dark.
    **{key: {"group": "lasers", "kind": "hold", "effect": "laser", "label": NAMES[laser], "params": {"laser": laser}}
       for key, laser in zip("bn", LASERS)},
    "l": {"group": "fx", "kind": "hold", "effect": "uv", "label": "UV", "params": {"level": 1.0}},
    "m": {"group": "fx", "kind": "hold", "effect": "fog", "label": "dym", "params": {"level": 1.0}},
}
for _action in ACTIONS.values():
    _action["default_lane"] = next(l["name"] for l in DEFAULT_LANES if l["group"] == _action["group"])


def _hold_bars(effect: str, grid) -> float:
    """How long a held key lasts at most, in bars."""
    if effect == "strobe":
        return STROBE_HOLD_SECONDS / grid.seconds_per_bar
    if effect == "fog":
        return FOG_MAX_SECONDS / grid.seconds_per_bar
    return {"laser": LASER_MAX_BARS, "uv": UV_MAX_BARS}.get(effect, HOLD_MAX_BARS)


def audition_item(key: str, bar: float, grid) -> tuple[Item, str, float | None]:
    """A key shown on the stage without recording it: (item, slot, longest hold in seconds or None).
    A latched key (heads, colours) fills its group's slot until the next key of that group; a held key
    (accents) has its own slot while held, never longer than a recorded one could be."""
    action = ACTIONS.get(key)
    if action is None:
        raise EditorError(f"klawisz „{key}” nic nie robi")
    params = copy.deepcopy(action["params"]) | {"label": action["label"]} | ({"only": action["only"]} if "only" in action else {})
    item = Item("reczne", action["effect"], bar, bar + 10_000, params)
    if action["kind"] != "hold":
        return item, action["group"], None
    return item, key, _hold_bars(action["effect"], grid) * grid.seconds_per_bar


class EditorError(ValueError):
    pass


def _label(item: Item) -> str:
    p = item.params
    if p.get("label"):
        return p["label"]
    if item.effect == "autoloop":
        return p["loop"]["name"]
    if item.effect == "fade":
        a, b = round(p["from"] * 100), round(p["to"] * 100)
        return f"Jasność {a}%" if a == b else f"{'Ściemnianie' if a > b else 'Rozjaśnianie'} {a}–{b}%"
    if item.effect == "home":
        return LOOKS[p["look"]]
    return {"hit": "błysk", "strobe": "strobo", "blackout": "blackout", "palette": p.get("palette", "kolory"), "uv": "UV", "fog": "dym",
            "laser": NAMES.get(p.get("laser"), "laser"),
            "move": f"{p.get('position', '')} {p.get('motion', '')}".strip()}.get(item.effect, item.effect)


def _text(file: Path) -> str | None:
    """What the file holds; None only when there is no such file. One that cannot be read just now is an error:
    taken for a missing one, going back to it would delete it."""
    try:
        return patient(lambda: file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError as error:
        raise EditorError(f"nie da się teraz odczytać pliku „{file.name}” ({error.strerror}), więc nic nie zmieniam: spróbuj jeszcze raz")


def not_saved(error: Exception) -> str:
    """Why the disk did not take it, in the owner's words."""
    cause = error if isinstance(error, OSError) else error.__context__
    why = "plik jest zajęty" if isinstance(cause, PermissionError) else getattr(cause, "strerror", None) or str(error)
    return f"nie udało się zapisać na dysku ({why}): zostało, jak było, spróbuj jeszcze raz"


def _write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(file.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    patient(os.replace, temp, file)


class Editor:
    def __init__(self, live):
        self.live = live
        self.open: dict[tuple[str, str], tuple] = {}   # (path, lane) -> item, mode, punch, key, latest end allowed
        self.history: dict[str, list] = {}             # what Cofnij goes back to, and what Ponów brings back
        self.future: dict[str, list] = {}
        self._future_kept: list = []
        self._before: dict[str, dict] = {}             # path -> its files before the change under way
        self._step: str | None = None                  # the track whose change was announced (_snapshot) and is not saved yet
        self.seen: dict[str, str | None] = {}          # path -> the version of the agent's proposal the page shows
        self.clipboard: dict | None = None             # copied blocks: items, their lanes' groups, the bar they count from

    # ---- the show being edited
    def show(self, path: str) -> Show:
        live = self.live
        if live.follower is None or not _same(path, live.show.track.get("path", "")):
            show = live._track_show(path, proposal=False)
        else:
            show = live.show
        if show is None:
            raise EditorError("ten utwór nie ma siatki beatów: przeanalizuj go w VirtualDJ (albo nie ma go w bazie)")
        lanes = show.track.setdefault("lanes", copy.deepcopy(DEFAULT_LANES))
        have = {l["group"] for l in lanes}
        for lane in DEFAULT_LANES:                  # shows from before a group existed get its lane
            if lane["group"] not in have and all(l["name"] != lane["name"] for l in lanes):
                muted = bool(lanes) and all(l.get("mute") for l in lanes)     # "Auto": the new lane is quiet too
                last = next((n for n, l in enumerate(lanes) if l["group"] == "fade"), len(lanes))   # "Jasność" stays last
                lanes.insert(last, copy.deepcopy(lane) | ({"mute": True} if muted else {}))
        return show

    # ---- keep the changes or go back
    # Everything is saved at once. The files as they were before the first change since you last decided wait in
    # shows/tracks/przed, so leaving a track (or starting the program again) can still ask.
    def _note(self, path: str) -> Path:
        return Path(self.live.shows_dir) / "przed" / f"{track_slug(path)}.json"

    def _files(self, path: str) -> tuple[Path, Path]:
        return Path(self.live.shows_dir) / f"{track_slug(path)}.json", _manual_path(self.live.analysis_dir, path)

    def _read_note(self, path: str) -> dict | None:
        text = _text(self._note(path))
        try:
            note = json.loads(text) if text is not None else {}
            return note if {"path", "since", "show", "sections", "plain"} <= set(note) else None
        except (ValueError, TypeError):
            return None

    def _mark(self, path: str, show: Show) -> None:
        """A change is coming: how the files are now (`plain`: the show itself, when it has no file yet)."""
        saved, sections = (_text(f) for f in self._files(path))
        plain = {"track": show.track, "bpm": show.grid.bpm, "first_beat": show.grid.first_beat,
                 "items": [asdict(i) for i in show.items]}
        self._before[path] = {"show": saved, "sections": sections, "plain": json.loads(json.dumps(plain))}

    def _changed(self, path: str) -> dict | None:
        try:
            note = self._read_note(path)
        except EditorError:                            # busy for a moment: the page asks again soon
            return None
        return {"since": note["since"]} if note else None

    def changes(self) -> list[dict]:
        """Tracks with changes nobody decided about yet, the latest first."""
        folder = Path(self.live.shows_dir) / "przed"
        found = []
        for file in folder.glob("*.json") if folder.is_dir() else []:
            try:
                path = json.loads(file.read_text(encoding="utf-8"))["path"]
                note = self._read_note(path)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if note:
                found.append({"path": path, "name": Path(path.replace("\\", "/")).stem, "since": note["since"]})
        return sorted(found, key=lambda c: c["since"], reverse=True)

    def keep(self, path: str) -> None:
        self._note(path).unlink(missing_ok=True)
        self._before.pop(path, None)

    def discard(self, path: str) -> None:
        """Back to the show and the parts from before the changes. Cofnij still brings the changes back."""
        note = self._read_note(path)
        if note is None:
            raise EditorError("nie ma zmian do odrzucenia")
        show = self.show(path)
        self._snapshot(path, show)
        data = json.loads(note["show"]) if note["show"] is not None else note["plain"]
        try:
            for file, text in zip(self._files(path), (note["show"], note["sections"])):
                self._put(file, text)
            self.keep(path)
        except OSError as error:                      # the note is still there: it can be done again
            self._cancel(path)
            raise EditorError(not_saved(error))
        self._step = None
        self.open = {k: v for k, v in self.open.items() if k[0] != path}
        show.items[:] = [Item(**i) for i in data["items"]]
        show.track.clear(); show.track.update(data["track"])
        self.live._library_at = -1e9
        self.live.forget_track(path)

    @staticmethod
    def _put(file: Path, text: str | None) -> None:
        file.unlink(missing_ok=True) if text is None else _write(file, text)

    def _save(self, path: str, show: Show) -> None:
        """The show goes to its file. When it cannot, the change does not stay in the program alone either."""
        target = Path(self.live.shows_dir) / f"{track_slug(path)}.json"
        try:
            note = self._read_note(path)
            if note is None and path in self._before:
                note = self._before[path] | {"path": path, "since": datetime.now().isoformat(timespec="minutes")}
                _write(self._note(path), json.dumps(note, ensure_ascii=False))
            save_show(show, target)
        except (OSError, EditorError) as error:
            if self._step != path:                    # the end of a recorded block: kept, the next change saves it too
                raise EditorError("nie udało się teraz zapisać na dysku końca nagrania: zapisze się z następną zmianą") from error
            state = self.history[path][-1]
            self._cancel(path)
            self._put_back(path, show, state)
            raise EditorError(not_saved(error))
        self._step = None
        self.live._library_at = -1e9                  # the library's show status of this track changed
        try:
            if note is not None:                      # undone by hand to exactly how it was: nothing to decide
                was = json.loads(note["show"]) if note["show"] is not None else note["plain"]
                if was == json.loads(target.read_text(encoding="utf-8")) and note["sections"] == _text(self._files(path)[1]):
                    self.keep(path)
        except (OSError, EditorError):
            pass                                      # saved all the same; they may be asked about nothing, that is all

    def _now(self, path: str, show: Show, take=None) -> tuple:
        # Blocks still being recorded are remembered by position: undo opens them again, so the next key or
        # Zakończ przebieg ends them (not the end of the track).
        opened = [(lane, next((n for n, i in enumerate(show.items) if i is entry[0]), None), entry[1:])
                  for (p, lane), entry in self.open.items() if p == path]
        return copy.deepcopy(show.items), copy.deepcopy(show.track), opened, take, _text(self._files(path)[1])

    def _snapshot(self, path: str, show: Show, take=None) -> None:
        """Before a change: remember the show for Cofnij. `take`: the recording this key belongs to."""
        self._mark(path, show)
        now = self._now(path, show, take)
        stack = self.history.setdefault(path, [])
        stack.append(now)
        self._step = path
        while len(stack) > UNDO_DEPTH:
            # A long recording gives up steps from its middle, never its beginning: it can still go as a whole.
            del stack[1 if stack[0][3] is not None and stack[0][3] == stack[1][3] else 0]
        self._future_kept = self.future.pop(path, [])

    def _cancel(self, path: str) -> None:
        """The change announced with _snapshot was refused: it is no step, and Ponów stays as it was."""
        self.history[path].pop()
        self._step = None
        if self._future_kept:
            self.future[path] = self._future_kept

    def _take_steps(self, path: str) -> int:
        """How many of the last steps belong to one recording."""
        stack = self.history.get(path) or []
        name = stack[-1][3] if stack else None
        return 0 if name is None else next((n for n, s in enumerate(reversed(stack)) if s[3] != name), len(stack))

    def undo(self, path: str, take: bool = False) -> None:
        """One step back, or (take) the whole last recording."""
        show = self.show(path)
        if not self.history.get(path):
            raise EditorError("nie ma czego cofnąć")
        steps = self._take_steps(path) if take else 1
        if not steps:
            raise EditorError("ostatnia zmiana to nie nagranie: użyj „Cofnij”")
        stack = self.history[path]
        now = self._now(path, show, stack[-1][3])
        self._restore(path, show, stack[-steps], now)
        del stack[-steps:]
        self.future.setdefault(path, []).append(now)

    def redo(self, path: str) -> None:
        show = self.show(path)
        if not self.future.get(path):
            raise EditorError("nie ma czego ponowić")
        back = self.future[path][-1]
        now = self._now(path, show, back[3])
        self._restore(path, show, back, now)
        self.future[path].pop()
        self.history.setdefault(path, []).append(now)

    def _restore(self, path: str, show: Show, state: tuple, now: tuple) -> None:
        """Back (or on) to `state`; if it cannot be saved, everything stays as it is `now`."""
        self._mark(path, show)
        self._step = None
        file = self._files(path)[1]                   # the owner's own parts of the track belong to the step, too
        try:
            if state[4] != now[4]:
                self._put(file, state[4])
            self._put_back(path, show, copy.deepcopy(state[:2]) + state[2:])
            self._save(path, show)
        except (OSError, EditorError) as error:
            self._put_back(path, show, copy.deepcopy(now[:2]) + now[2:])
            try:
                if state[4] != now[4]:
                    self._put(file, now[4])
            except OSError:
                pass
            raise EditorError(not_saved(error))

    def _put_back(self, path: str, show: Show, state: tuple) -> None:
        """The show in the program as it was remembered, with the blocks that were still being recorded."""
        items, track, opened, *_ = state
        show.items[:] = items
        show.track.clear(); show.track.update(track)
        self.open = {k: v for k, v in self.open.items() if k[0] != path}
        for lane, n, entry in opened:
            if n is not None and n < len(show.items):
                self.open[(path, lane)] = (show.items[n], *entry)

    # ---- an agent's proposal
    def accept(self, path: str, version: str | None = None) -> None:
        """The proposal becomes the show, one step for Cofnij. `version`: the one looked at (else: the page showed)."""
        self._snapshot(path, self.show(path))
        try:
            self.live.library().accept(path, version or self.seen.get(path))
        except (ValueError, OSError) as error:
            self._cancel(path)
            raise EditorError(not_saved(error) if isinstance(error, OSError) else str(error))
        self._step = None

    # ---- recording
    def press(self, path: str, key: str, bar: float, down: bool, lane: str, mode: str = "overdub",
              punch: list | None = None, quantize: float = 0.0, take=None):
        action = ACTIONS.get(key)
        if action is None:
            raise EditorError(f"klawisz „{key}” nic nie robi")
        if mode not in ("overdub", "replace"):
            raise EditorError("tryb: dogrywanie albo zastępowanie")
        show = self.show(path)
        lanes = {l["name"]: l for l in show.track["lanes"]}
        if lane not in lanes:
            raise EditorError(f"nie ma ścieżki „{lane}”")
        if lanes[lane]["group"] != action["group"]:
            raise EditorError(f"ścieżka {lane} nagrywa {lanes[lane]['group']}, a ten klawisz to {action['group']}")
        if quantize:
            bar = 1.0 + round((bar - 1.0) * 4 / quantize) * quantize / 4
        if not down:
            if action["kind"] == "hold":
                opened = self.open.get((path, lane))
                if opened and opened[3] == key and opened[0] in self.show(path).items:
                    self._close(path, lane, min(bar, punch[1]) if punch else bar)
            return None
        if punch and not punch[0] <= bar < punch[1]:
            return None
        self._snapshot(path, show, take)
        ended = (path, lane) in self.open
        if ended:
            self._close(path, lane, bar, save=False)
        end = punch[1] if punch else self._end(show)
        if action["kind"] == "hold":
            # Held from the first moment within the limits: a key never released (window lost focus,
            # program closed) cannot leave a long strobe, laser or blackout behind.
            cap = bar + _hold_bars(action["effect"], show.grid)
            end = min(end, cap)
        else:
            cap = float("inf")
        item = Item("reczne", action["effect"], bar, max(end, bar + MIN_LENGTH),
                    copy.deepcopy(action["params"]) | {"lane": lane, "label": action["label"]}
                    | ({"only": action["only"]} if "only" in action else {}))
        refused = self._add(show, item, set(validate(show, self.live.rig)))
        if refused:
            self._cancel(path)
            if ended:
                self._save(path, show)              # the block before it did end here: the file must say so too
            raise EditorError(refused)
        self.open[(path, lane)] = (item, mode, punch, key, cap)
        self._save(path, show)
        return item

    def _add(self, show: Show, item: Item, known: set[str]) -> str:
        """Add your block if the rules allow it; otherwise the show stays as it was and the reason comes back."""
        was = list(show.items)
        self._taken(item)
        show.items.append(item)
        new = [e for e in validate(show, self.live.rig) if e not in known]
        if new:
            show.items[:] = was
            return new[0]
        return ""

    def stop(self, path: str, bar: float) -> None:
        errors = []
        if not any(k[0] == path for k in self.open):
            return                                    # nothing recorded: the generated show stays unsaved
        for (p, lane) in [k for k in self.open if k[0] == path]:
            try:
                self._close(path, lane, bar, save=False)
            except EditorError as error:
                errors.append(str(error))
        self._save(path, self.show(path))
        if errors:
            raise EditorError(errors[0])

    def drop_open(self, path: str) -> None:
        """Forget unfinished items of a track (its show was reloaded)."""
        self.open = {k: v for k, v in self.open.items() if not _same(k[0], path)}

    def _close(self, path: str, lane: str, bar: float, save: bool = True) -> None:
        item, mode, punch, _, cap = self.open.pop((path, lane))
        show = self.show(path)
        if item not in show.items:                   # deleted or reloaded meanwhile
            return
        item.end_bar = min(max(bar, item.start_bar + MIN_LENGTH), cap)
        if punch:
            item.end_bar = min(item.end_bar, punch[1])
        before = set(validate(Show(show.track, show.grid, [i for i in show.items if i is not item]), self.live.rig))
        new = [e for e in validate(show, self.live.rig) if e not in before]
        if new:
            show.items.remove(item)
            if save:
                self._save(path, show)
            raise EditorError(new[0])
        if mode == "replace":
            self._clear(show, lane, item)
        if save:
            self._save(path, show)

    @staticmethod
    def _clear(show: Show, lane: str, keep: Item) -> None:
        a, b = keep.start_bar, keep.end_bar
        out = []
        for other in show.items:
            if other is keep or other.layer != "reczne" or other.params.get("lane") != lane \
                    or other.end_bar <= a or other.start_bar >= b:
                out.append(other)
                continue
            if other.start_bar < a:
                out.append(Item(other.layer, other.effect, other.start_bar, a, copy.deepcopy(other.params)))
            if other.end_bar > b:
                out.append(Item(other.layer, other.effect, b, other.end_bar,
                                begin_later(copy.deepcopy(other.params), b - other.start_bar)))
        show.items[:] = out

    @staticmethod
    def _end(show: Show) -> float:
        ends = [s["end_bar"] for s in show.track.get("sections", [])] + [i.end_bar for i in show.items]
        return max(ends) if ends else 1000.0

    # ---- lanes, items, sections, style
    def set_lanes(self, path: str, changes: dict, auto_mute: bool | None = None) -> None:
        show = self.show(path)
        self._snapshot(path, show)
        for lane in show.track["lanes"]:
            for field in ("mute", "solo"):
                if field in changes.get(lane["name"], {}):
                    lane[field] = bool(changes[lane["name"]][field])
        if auto_mute is not None:
            show.track["auto_mute"] = bool(auto_mute)
        self._save(path, show)

    def delete_item(self, path: str, index: int) -> None:
        show = self.show(path)
        gone = show.items[self._index(show, index)]
        self._snapshot(path, show)
        self.open = {k: v for k, v in self.open.items() if v[0] is not gone}
        del show.items[index]
        self._save(path, show)

    @staticmethod
    def _taken(item: Item) -> None:
        """A strobe the owner moves, stretches or cuts is their from now on, whoever made it; so is a block of an agent
        that they correct: the agent's next proposal does not take it away."""
        if by_agent(item) or item.effect == "strobe" and not own_strobe(item):
            item.params = item.params | {"own": True}

    def move_item(self, path: str, index: int, start: float, end: float) -> None:
        show = self.show(path)
        item = show.items[self._index(show, index)]
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (start, end)):
            raise EditorError("początek i koniec bloku to liczby taktów")
        if end <= start:
            raise EditorError("koniec przed początkiem")
        if end - start < min(MIN_BARS, item.end_bar - item.start_bar) - 1e-9:    # an older shorter block may stay
            raise EditorError(TOO_THIN)
        self._inside(show, start, end, item.end_bar)
        self._snapshot(path, show)
        known, old, params = set(validate(show, self.live.rig)), (item.start_bar, item.end_bar), item.params
        if abs((end - start) - (old[1] - old[0])) > 1e-6:     # trimmed, not moved: what is left plays as it did
            item.params = begin_later(params, start - old[0])
        item.start_bar, item.end_bar = float(start), float(end)
        self._taken(item)
        errors = [e for e in validate(show, self.live.rig) if e not in known]      # an old fault elsewhere is no reason
        if errors:
            item.params = params
            item.start_bar, item.end_bar = old
            self._cancel(path)
            raise EditorError(errors[0])
        self._save(path, show)

    # ---- several blocks at once: each call is one step of undo
    def _mine(self, show: Show, indexes) -> list[Item]:
        if not isinstance(indexes, list) or not indexes or any(isinstance(n, bool) for n in indexes):
            raise EditorError("najpierw zaznacz klocki")
        items = [show.items[self._index(show, n)] for n in sorted(set(indexes), key=str)]
        if any(i.layer != "reczne" for i in items):
            raise EditorError("tak można tylko z twoimi klockami, nie z tym, co gra automat")
        return sorted(items, key=lambda i: i.start_bar)

    def _any(self, show: Show, indexes) -> list[Item]:
        """The blocks of these numbers, yours or the automation's (its next working out makes its own again)."""
        if not isinstance(indexes, list) or not indexes or any(isinstance(n, bool) for n in indexes):
            raise EditorError("najpierw zaznacz klocki")
        return [show.items[self._index(show, n)] for n in dict.fromkeys(indexes)]

    @staticmethod
    def _part(item: Item, start: float, end: float) -> dict:
        """The params of the part of a block between two bars inside it, so that the light there stays as it was."""
        params = begin_later(part_params(item, start, end), start - item.start_bar)
        if item.effect == "fade":
            a, b = params["from"], params["to"]
            level = lambda bar: round(a + (b - a) * (bar - item.start_bar) / (item.end_bar - item.start_bar), 6)
            params["from"] = a if start == item.start_bar else level(start)
            params["to"] = b if end == item.end_bar else level(end)
        return params

    @staticmethod
    def _number(value, what: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise EditorError(f"{what} to liczba taktów")
        return float(value)

    def copy_items(self, path: str, indexes: list, anchor: float | None = None) -> int:
        """Remember these blocks as they are now. `anchor`: the bar the copy counts from (the start of a part);
        without it the bar of the first block (pressed up to 1/8 of a bar early still counts as the next one)."""
        show = self.show(path)
        items = self._mine(show, indexes)
        if anchor is None:
            anchor = math.floor(items[0].start_bar + EARLY_BARS)
        groups = {lane["name"]: lane["group"] for lane in show.track["lanes"]}
        self.clipboard = {"items": copy.deepcopy(items), "anchor": self._number(anchor, "początek kopii"),
                          "groups": [groups.get(i.params.get("lane")) for i in items]}
        return len(items)

    def paste_items(self, path: str, at: float | None = None) -> dict:
        """The copied blocks from the whole bar nearest to `at` (None: right after the originals). Blocks that do not
        fit (the end of the track, the rules of the strobe) are left out: {"ids", "skipped", "why"}."""
        if self.clipboard is None:
            raise EditorError("nie ma czego wkleić: najpierw zaznacz i skopiuj klocki")
        items, anchor = self.clipboard["items"], self.clipboard["anchor"]
        if at is None:
            at = math.ceil(max(i.end_bar for i in items) - EARLY_BARS)
        shift = math.floor(self._number(at, "miejsce wklejenia") + 0.5) - anchor
        show = self.show(path)
        lanes = {lane["name"]: lane["group"] for lane in show.track["lanes"]}
        self._snapshot(path, show)
        known, added, why = set(validate(show, self.live.rig)), [], []
        for item, group in zip(items, self.clipboard["groups"]):
            new = Item(item.layer, item.effect, item.start_bar + shift, item.end_bar + shift, copy.deepcopy(item.params))
            if group is not None and lanes.get(new.params.get("lane")) != group:      # another track, other lanes
                new.params["lane"] = next((name for name, g in lanes.items() if g == group), new.params.get("lane"))
            try:
                self._inside(show, new.start_bar, new.end_bar)
            except EditorError as error:
                why.append(str(error))
                continue
            refused = self._add(show, new, known)
            why.append(refused) if refused else added.append(new)
        if not added:
            self._cancel(path)
            raise EditorError(why[0])
        self._save(path, show)
        ids = [n for n, i in enumerate(show.items) if any(i is new for new in added)]
        return {"ids": ids, "skipped": len(why), "why": why[0] if why else ""}

    def move_items(self, path: str, indexes: list, delta: float) -> None:
        """Move these blocks by the same number of bars; all of them or none."""
        show = self.show(path)
        items, delta = self._mine(show, indexes), self._number(delta, "przesunięcie")
        for item in items:
            self._inside(show, item.start_bar + delta, item.end_bar + delta, item.end_bar)
        self._snapshot(path, show)
        known = set(validate(show, self.live.rig))
        old = [(i.start_bar, i.end_bar, i.params) for i in items]
        for item in items:
            item.start_bar, item.end_bar = round(item.start_bar + delta, 6), round(item.end_bar + delta, 6)
            self._taken(item)
        errors = [e for e in validate(show, self.live.rig) if e not in known]
        if errors:
            for item, was in zip(items, old):
                item.start_bar, item.end_bar, item.params = was
            self._cancel(path)
            raise EditorError(errors[0])
        self._save(path, show)

    def delete_items(self, path: str, indexes: list) -> None:
        show = self.show(path)
        gone = {id(i) for i in self._mine(show, indexes)}
        self._snapshot(path, show)
        self.open = {k: v for k, v in self.open.items() if id(v[0]) not in gone}
        show.items[:] = [i for i in show.items if id(i) not in gone]
        self._save(path, show)

    # ---- cutting
    def split_items(self, path: str, indexes: list | None, at: float) -> dict:
        """Cut these blocks (None: every block of yours there) in two at bar `at`, without changing the lights.
        Returns the second halves: {"ids", "skipped", "why"}."""
        show, at = self.show(path), round(self._number(at, "miejsce cięcia"), 6)
        if indexes is None:
            items = [i for i in show.items if i.layer == "reczne" and i.start_bar < at < i.end_bar]
        else:
            items = self._any(show, indexes)
        self._snapshot(path, show)
        known, added, why = set(validate(show, self.live.rig)), [], []
        for item in items:
            over = self._on_top(show, item, at)
            if any(entry[0] is item for entry in self.open.values()):
                why.append("ten klocek jeszcze się nagrywa: najpierw skończ nagrywanie")
            elif not item.start_bar + MIN_BARS - 1e-9 <= at <= item.end_bar - MIN_BARS + 1e-9:
                why.append("tu nie ma klocka do przecięcia: ustaw odtwarzanie w jego środku")
            elif over is not None:
                why.append(f"w tym miejscu na klocku leży inny („{_label(over)}”): przetnij obok")
            else:
                end, params = item.end_bar, item.params
                self._taken(item)
                second = Item(item.layer, item.effect, at, item.end_bar, self._part(item, at, item.end_bar))
                item.params, item.end_bar = self._part(item, item.start_bar, at), at
                show.items.append(second)
                errors = [e for e in validate(show, self.live.rig) if e not in known]
                if not errors:
                    added.append(second)
                    continue
                why.append(errors[0])
                show.items.pop()
                item.end_bar, item.params = end, params
        if not added:
            self._cancel(path)
            raise EditorError(why[0] if why else "tu nie ma twojego klocka: ustaw odtwarzanie na klocku")
        self._save(path, show)
        return {"ids": [n for n, i in enumerate(show.items) if any(i is new for new in added)],
                "skipped": len(why), "why": why[0] if why else ""}

    def trim_items(self, path: str, indexes: list | None, at: float, side: str) -> dict:
        """Cut off what these blocks (None: every block of yours there) have before bar `at` ("start") or after it
        ("end"); what is left plays as it did. {"ids", "skipped", "why"}."""
        if side not in ("start", "end"):
            raise EditorError("co uciąć: początek albo koniec")
        show, at = self.show(path), round(self._number(at, "miejsce cięcia"), 6)
        if indexes is None:
            items = [i for i in show.items if i.layer == "reczne" and i.start_bar < at < i.end_bar]
        else:
            items = self._any(show, indexes)
        self._snapshot(path, show)
        known, done, why = set(validate(show, self.live.rig)), [], []
        for item in items:
            if any(entry[0] is item for entry in self.open.values()):
                why.append("ten klocek jeszcze się nagrywa: najpierw skończ nagrywanie")
                continue
            start, end = (at, item.end_bar) if side == "start" else (item.start_bar, at)
            if not (item.start_bar < at < item.end_bar and end - start >= MIN_BARS - 1e-9):
                why.append("tu nie ma klocka do ucięcia: ustaw odtwarzanie w jego środku")
                continue
            was = item.start_bar, item.end_bar, item.params
            item.params = self._part(item, start, end)
            item.start_bar, item.end_bar = start, end
            if by_agent(item):
                self._taken(item)
            errors = [e for e in validate(show, self.live.rig) if e not in known]
            if errors:
                item.start_bar, item.end_bar, item.params = was
                why.append(errors[0])
            else:
                done.append(item)
        if not done:
            self._cancel(path)
            raise EditorError(why[0] if why else "tu nie ma twojego klocka: ustaw odtwarzanie na klocku")
        self._save(path, show)
        return {"ids": [n for n, i in enumerate(show.items) if any(i is d for d in done)],
                "skipped": len(why), "why": why[0] if why else ""}

    def set_length(self, path: str, indexes: list, bars: float) -> None:
        """These blocks last exactly this many bars from where each begins; all of them or none."""
        show = self.show(path)
        items, bars = self._any(show, indexes), self._number(bars, "długość")
        if bars < MIN_BARS - 1e-9:
            raise EditorError(TOO_THIN)
        for item in items:
            self._inside(show, item.start_bar, item.start_bar + bars, item.end_bar)
        self._snapshot(path, show)
        known, old = set(validate(show, self.live.rig)), [(i.end_bar, i.params) for i in items]
        for item in items:
            item.end_bar = round(item.start_bar + bars, 6)
            self._taken(item)
        errors = [e for e in validate(show, self.live.rig) if e not in known]
        if errors:
            for item, was in zip(items, old):
                item.end_bar, item.params = was
            self._cancel(path)
            raise EditorError(errors[0])
        self._save(path, show)

    def _on_top(self, show: Show, item: Item, at: float) -> Item | None:
        """A block of yours that covers `item` at this bar: it started later, so it wins. After a cut there the
        second half would start later still and come out on top."""
        def works_on(i):
            lamps = self._lamps(i)
            return set(self.live.rig.fixtures) if lamps == "*" else set(lamps)
        for other in show.items:
            if other is item or other.layer != item.layer or other.effect == "blackout" or item.effect == "blackout" \
                    or (other.effect == "fade") != (item.effect == "fade") \
                    or not item.start_bar <= other.start_bar <= at < other.end_bar:
                continue
            a, b = item.params.get("only"), other.params.get("only")
            if (a is None or b is None or set(a) & set(b)) and works_on(item) & works_on(other):
                return other
        return None

    def set_item(self, path: str, index: int, solo: bool | None = None, gain: float | None = None) -> None:
        """"Solo mój" and the block's brightness (0..1) for a recorded colour or movement block."""
        show = self.show(path)
        item = show.items[self._index(show, index)]
        if item.layer != "reczne" or not item.params.get("only"):
            raise EditorError("solo i jasność mają tylko twoje bloki ruchu głów i kolorów")
        if solo is None and gain is None:
            raise EditorError("nic do zmiany: podaj solo albo jasność")
        if solo is not None and not isinstance(solo, bool):
            raise EditorError("solo: włączone albo wyłączone (true/false)")
        if gain is not None:
            if isinstance(gain, bool) or not isinstance(gain, (int, float)) or not 0 <= gain <= 1:
                raise EditorError("jasność bloku: od 0 do 100%")
        self._snapshot(path, show)
        self._taken(item)
        if solo is not None:
            if solo:
                item.params["solo"] = True
            else:
                item.params.pop("solo", None)
        if gain is not None:
            item.params["gain"] = round(float(gain), 3)
        self._save(path, show)

    def _inside(self, show: Show, start: float, end: float, own_end: float = 0.0) -> None:
        """Inside the track: from bar 1 to its end (the last part's end; a block that already reaches further,
        from an older version, may keep its end)."""
        sections = show.track.get("sections")
        limit = max([s["end_bar"] for s in sections] + [own_end]) if sections else self._end(show)
        if start < 1 or end > limit:
            raise EditorError(f"blok musi być w utworze: od taktu 1 do {+round(limit, 3)}")

    # ---- "Jasność": blocks that dim or brighten evenly from their start to their end
    def add_fade(self, path: str, start: float, end: float, level_from: float = 1.0, level_to: float = 0.0,
                 groups: list | None = None) -> int:
        """A new brightness block; returns its number."""
        show = self.show(path)
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (start, end)):
            raise EditorError("początek i koniec bloku to liczby taktów")
        if end - start < MIN_BARS - 1e-9:
            raise EditorError(TOO_THIN)
        self._inside(show, start, end)
        lane = next(l["name"] for l in show.track["lanes"] if l["group"] == "fade")
        params = self._fade_params(level_from, level_to, list(LAMP_GROUPS) if groups is None else groups)
        self._snapshot(path, show)
        show.items.append(Item("reczne", "fade", float(start), float(end), params | {"lane": lane}))
        self._save(path, show)
        return len(show.items) - 1

    def record_fades(self, path: str, moves: dict, take=None) -> int:
        """Brightness sliders moved while the music played: {group: {"from", "to": the bars it was recorded over,
        "parts": [{"start", "end", "from", "to"}]}} (no part: the slider stood at 100 %). Over those bars they replace
        what "Jasność" did with that group before. Returns how many blocks were made."""
        show = self.show(path)
        limit = max([s["end_bar"] for s in show.track.get("sections") or []] or [self._end(show)])
        clean = self._moves(moves, limit)
        lane = next(l["name"] for l in show.track["lanes"] if l["group"] == "fade")
        self._snapshot(path, show, take)
        known, made, was = set(validate(show, self.live.rig)), 0, list(show.items)
        for group, (a, b, parts) in clean.items():
            self._carve(show, group, a, b)
            for start, end, x, y in parts:
                show.items.append(Item("reczne", "fade", start, end, self._fade_params(x, y, [group]) | {"lane": lane}))
                made += 1
        errors = [e for e in validate(show, self.live.rig) if e not in known]
        if errors:
            show.items[:] = was
            self._cancel(path)
            raise EditorError(errors[0])
        self._save(path, show)
        return made

    def _moves(self, moves, limit: float) -> dict[str, tuple]:
        """The recorded movements, checked and cut at the end of the track."""
        if not isinstance(moves, dict) or not moves or any(g not in LAMP_GROUPS for g in moves):
            raise EditorError("nagranie suwaków: podaj głowy, PAR-y albo COB")
        out = {}
        for group, move in moves.items():
            try:
                a, b = (self._number(move[k], "nagranie suwaka") for k in ("from", "to"))
                parts = [tuple(self._number(p[k], "nagranie suwaka") for k in ("start", "end", "from", "to")) for p in move["parts"]]
            except (KeyError, TypeError) as error:
                raise EditorError(f"nagranie suwaka: {error!r}")
            if not 1 <= a < b:
                raise EditorError("nagranie suwaka: zły zakres taktów")
            if len(parts) > MAX_FADER_PARTS:
                raise EditorError("nagranie suwaka jest za długie, nagraj je w dwóch częściach")
            last, kept = a, []
            for start, end, x, y in parts:
                if start < last - 1e-6 or end - start < MIN_BARS - 1e-6 or end > b + 1e-6 or not (0 <= x <= 1 and 0 <= y <= 1):
                    raise EditorError("nagranie suwaka: kawałki po kolei, w zakresie, jasność od 0 do 100%")
                last = end
                if limit - start >= MIN_BARS:
                    cut = min(end, limit)
                    kept.append((start, cut, x, x + (y - x) * (cut - start) / (end - start)))
            out[group] = (a, min(b, limit), kept)
        return out

    @staticmethod
    def _carve(show: Show, group: str, a: float, b: float) -> None:
        """Take this group of lamps out of every brightness block between bars a and b; the rest stays as it lit."""
        out = []
        for item in show.items:
            groups = item.params.get("groups", []) if item.effect == "fade" else []
            if group not in groups or item.end_bar <= a or item.start_bar >= b:
                out.append(item)
                continue
            x, y, s, e = item.params["from"], item.params["to"], item.start_bar, item.end_bar
            at = lambda bar: round(x + (y - x) * (bar - s) / (e - s), 6)
            left, right = max(a, s), min(b, e)
            for start, end, lamps in ((s, left, groups), (left, right, [g for g in groups if g != group]), (right, e, groups)):
                if lamps and end - start >= MIN_BARS - 1e-9:
                    out.append(Item(item.layer, "fade", start, end,
                                    copy.deepcopy(item.params) | {"from": at(start), "to": at(end), "groups": list(lamps)}))
        show.items[:] = out

    def set_fade(self, path: str, index: int, level_from: float | None = None, level_to: float | None = None,
                 groups: list | None = None) -> None:
        """Change a brightness block: its first or last brightness (0..1), its lamps."""
        show = self.show(path)
        item = show.items[self._index(show, index)]
        if item.effect != "fade":
            raise EditorError("to nie jest klocek jasności")
        if level_from is None and level_to is None and groups is None:
            raise EditorError("nic do zmiany: podaj początek, koniec albo lampy")
        p = item.params
        params = self._fade_params(p["from"] if level_from is None else level_from,
                                   p["to"] if level_to is None else level_to, p["groups"] if groups is None else groups)
        self._snapshot(path, show)
        p.update(params)
        self._taken(item)
        self._save(path, show)

    @staticmethod
    def _fade_params(a, b, groups) -> dict:
        for value in (a, b):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise EditorError("jasność: od 0 do 100%")
        if not isinstance(groups, list) or not groups or any(g not in list(LAMP_GROUPS) for g in groups):
            raise EditorError("wybierz co najmniej jedne lampy: głowy, PAR-y albo COB")
        return {"from": round(float(a), 3), "to": round(float(b), 3), "groups": [g for g in LAMP_GROUPS if g in groups]}

    # ---- "Dom": blocks for the home lamps
    def add_home(self, path: str, start: float, end: float, look: str = "wave", lamps: list | None = None,
                 colors: list | None = None, level: float = 1.0) -> int:
        """A new block for the home lamps; returns its number."""
        show = self.show(path)
        start, end = self._number(start, "początek klocka"), self._number(end, "koniec klocka")
        if end - start < MIN_BARS - 1e-9:
            raise EditorError(TOO_THIN)
        self._inside(show, start, end)
        lane = next(l["name"] for l in show.track["lanes"] if l["group"] == "home")
        params = self._home_params({"look": look, "lamps": list(HOME_GROUPS) if lamps is None else lamps, "colors": colors, "level": level})
        self._snapshot(path, show)
        show.items.append(Item("reczne", "home", start, end, params | {"lane": lane}))
        self._save(path, show)
        return len(show.items) - 1

    def add_fx(self, path: str, effect: str, start, end, level=1.0) -> int:
        """A new block of UV or smoke; returns its number."""
        if effect not in ("uv", "fog"):
            raise EditorError("klocek: UV albo dym")
        show = self.show(path)
        start, end = self._number(start, "początek klocka"), self._number(end, "koniec klocka")
        if end - start < MIN_BARS - 1e-9:
            raise EditorError(TOO_THIN)
        self._inside(show, start, end)
        lane = next(l["name"] for l in show.track["lanes"] if l["group"] == "fx")
        known = set(validate(show, self.live.rig))
        self._snapshot(path, show)
        refused = self._add(show, Item("reczne", effect, start, end, {"level": level, "lane": lane, "label": {"uv": "UV", "fog": "dym"}[effect]}), known)
        if refused:
            self._cancel(path)
            raise EditorError(refused)
        self._save(path, show)
        return len(show.items) - 1

    def set_fx(self, path: str, index: int, level) -> None:
        """How strong a block of UV or smoke is."""
        show = self.show(path)
        item = show.items[self._index(show, index)]
        if item.effect not in ("uv", "fog"):
            raise EditorError("to nie jest klocek UV ani dymu")
        if isinstance(level, bool) or not isinstance(level, (int, float)) or not 0 < level <= 1:
            raise EditorError("siła: od 1 do 100%")
        self._snapshot(path, show)
        item.params = item.params | {"level": round(float(level), 2)}
        self._taken(item)
        self._save(path, show)

    def set_home(self, path: str, index: int, changes: dict) -> None:
        """Change a block for the home lamps: "look", "lamps", "colors" (None: the show's), "level"."""
        show = self.show(path)
        item = show.items[self._index(show, index)]
        if item.effect != "home":
            raise EditorError("to nie jest klocek świateł domowych")
        changes = {k: v for k, v in changes.items() if k in ("look", "lamps", "colors", "level")}
        if not changes:
            raise EditorError("nic do zmiany: podaj efekt, światła, kolory albo jasność")
        params = self._home_params(item.params | changes)
        self._snapshot(path, show)
        item.params = params
        self._taken(item)
        self._save(path, show)

    def set_home_auto(self, path: str, on) -> None:
        """The automation's own ideas for the home lamps, or (off) they follow the stage lamps."""
        if not isinstance(on, bool):
            raise EditorError("światła domowe: włączone albo wyłączone (true/false)")
        show = self.show(path)
        self._snapshot(path, show)
        if on:
            show.track.pop("home", None)
        else:
            show.track["home"] = "follow"
        self._save(path, show)

    @staticmethod
    def _home_params(params: dict) -> dict:
        wrong = home_problem(params)
        if wrong:
            raise EditorError(wrong)
        out = {k: v for k, v in params.items() if v is not None and (k != "skip" or params["look"] == "hit")}
        return out | {"lamps": [g for g in HOME_GROUPS if g in params["lamps"]], "level": round(float(params.get("level", 1.0)), 3)}

    @staticmethod
    def _index(show: Show, index: int) -> int:
        if not isinstance(index, int) or not 0 <= index < len(show.items):
            raise EditorError("nie ma takiego elementu")
        return index

    def set_sections(self, path: str, sections: list[Section]) -> None:
        try:
            check_sections(sections)
        except ValueError as error:
            raise EditorError(str(error))
        sections = sorted(sections, key=lambda s: s.start_bar)
        self._regenerate(path, sections, None)
        try:
            save_manual(self.live.analysis_dir, path, sections)
        except OSError as error:                      # the show and its parts go together
            self.undo(path)
            self.future[path] = self._future_kept
            raise EditorError(not_saved(error))

    def set_style(self, path: str, style: str) -> None:
        if style not in styles():
            raise EditorError(f"nieznany styl „{style}”")
        show = self.show(path)
        self._regenerate(path, self._sections(show), style, None, {style})

    def set_sense(self, path: str, value, hold: bool = False) -> None:
        """The "Czułość" slider, 0..1: how much the automation plays the kicks and claps it hears. `hold`: the slider
        is still being dragged, the lights follow but nothing is saved yet (and it is one step for Cofnij)."""
        from .beats import load
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise EditorError("czułość: od 0 do 100%")
        show = self.show(path)
        beats = show.track.get("beats") or load(self.live.analysis_dir, path, show.grid)
        if beats is None and value:
            raise EditorError("jeszcze słucham tego utworu: spróbuj za chwilę")
        before = self.__dict__.setdefault("_sense_before", {})
        if hold:
            before.setdefault(path, (show.track.get("sense"), show.track.get("beats")))
        else:
            for name, was in zip(("sense", "beats"), before.pop(path, (show.track.get("sense"), show.track.get("beats")))):
                show.track.pop(name, None)
                if was is not None:
                    show.track[name] = was
            self._snapshot(path, show)
        show.track["sense"] = round(float(value), 2)
        if beats is not None:
            show.track["beats"] = beats
        if not hold:
            self._save(path, show)

    def set_contrast(self, path: str, value, hold: bool = False) -> None:
        """The "Kontrast" slider, 0..1: how much darker the automation's quiet moments are. `hold`: still being dragged."""
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise EditorError("kontrast: od 0 do 100%")
        show = self.show(path)
        before = self.__dict__.setdefault("_contrast_before", {})
        if hold:
            before.setdefault(path, show.track.get("contrast"))
        else:
            was = before.pop(path, show.track.get("contrast"))
            show.track.pop("contrast", None)
            if was is not None:
                show.track["contrast"] = was
            self._snapshot(path, show)
        show.track["contrast"] = round(float(value), 2)
        if not hold:
            self._save(path, show)

    def put_style(self, path: str, style: str, start, end, was=None) -> None:
        """A block of another style from bar `start` to `end`, over what is there. `was`: the block it replaces
        (moved, stretched or given another style), by the bar it started at."""
        show = self.show(path)
        if style not in [*styles(), *(show.track.get("presets") or {})]:
            raise EditorError(f"nieznany styl „{style}”")
        if not show.track.get("sections"):
            raise EditorError("ten pokaz nie ma sekcji: najpierw je zapisz")
        last = show.track["sections"][-1]["end_bar"]
        for value in (start, end):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise EditorError("klocek stylu: podaj takty")
        a, b = max(1, round(start)), min(last, round(end))
        if b <= a:
            raise EditorError("klocek stylu musi mieć co najmniej takt i mieścić się w utworze")
        old = show.track.get("style_blocks") or []
        if was is not None and all(o["start_bar"] != was for o in old):
            raise EditorError("tego klocka stylu już nie ma")
        blocks = put_block([o for o in old if o["start_bar"] != was], {"style": style, "start_bar": a, "end_bar": b})
        if blocks != old:                                  # put here now: the preset as it is now
            new = all(o["style"] != style for o in old if o["start_bar"] == was)
            self._regenerate(path, self._sections(show), None, blocks, {style} if new else ())

    def delete_style(self, path: str, start) -> None:
        show = self.show(path)
        old = show.track.get("style_blocks") or []
        rest = [o for o in old if o["start_bar"] != start]
        if len(rest) == len(old):
            raise EditorError("tego klocka stylu już nie ma")
        self._regenerate(path, self._sections(show), None, rest)

    def use_preset(self, path: str, name: str, was: str | None = None) -> None:
        """The show made again with this preset as it is now (`was`: under its new name)."""
        show = self.show(path)
        new = lambda style: name if style == was else style
        blocks = [b | {"style": new(b["style"])} for b in show.track.get("style_blocks") or []]
        self._regenerate(path, self._sections(show), new(show.track.get("style")), blocks, {name})

    @staticmethod
    def _sections(show: Show) -> list[Section]:
        return [Section(s["kind"], s["start_bar"], s["end_bar"]) for s in show.track.get("sections", [])]

    def _regenerate(self, path: str, sections: list[Section], style: str | None, blocks: list[dict] | None = None, refresh=()) -> None:
        show = self.show(path)
        self._snapshot(path, show)
        style = style or show.track.get("style", "bigroom")
        if style not in [*styles(), *(show.track.get("presets") or {})]:
            style = "bigroom"
        try:
            fresh = remake(show, sections, self.live.rig, self.live.autoloops.bank, style, blocks, refresh)
        except ValueError as error:                        # e.g. none of your patterns suits this tempo
            self._cancel(path)
            raise EditorError(str(error))
        old_items, old_track = list(show.items), dict(show.track)
        show.items[:] = fresh.items
        show.track.clear(); show.track.update(fresh.track)
        errors = validate(show, self.live.rig)
        if errors:
            show.items[:] = old_items
            show.track.clear(); show.track.update(old_track)
            self._cancel(path)
            raise EditorError(errors[0])
        self._save(path, show)

    # ---- what the page draws
    def state(self, path: str) -> dict:
        show = self.show(path)
        bars = int(self._end(show)) - 1
        from .presets import everything
        now, own = everything(), show.track.get("presets") or {}
        return {"presets": list(now), "presets_changed": [n for n, spec in own.items() if now.get(n, spec) != spec],
                "path": path, "name": Path(path.replace("\\", "/")).name, "bpm": round(show.grid.bpm, 2),
                "first_beat": show.grid.first_beat, "heard_grid": self.live.music.about(path) if self.live.music else None, "bars": bars, "style": show.track.get("style"),
                "styles": styles(), "style_blocks": show.track.get("style_blocks") or [], "sections": show.track.get("sections", []),
                "lanes": show.track["lanes"], "auto_mute": bool(show.track.get("auto_mute")),
                "items": [{"id": n, "layer": i.layer, "effect": i.effect, "start": i.start_bar, "end": i.end_bar,
                           "lane": i.params.get("lane", "AUTO" if i.layer == "auto" else None), "label": _label(i),
                           "solo": bool(i.params.get("solo")), "gain": i.params.get("gain", 1.0),
                           "own": i.layer == "reczne" and bool(i.params.get("only")),
                           "lamps": self._lamps(i)}
                          | ({k: i.params[k] for k in ("from", "to", "groups")} if i.effect == "fade" else {})
                          | ({"look": i.params["look"], "groups": i.params["lamps"], "colors": i.params.get("colors"),
                              "level": i.params.get("level", 1.0)} if i.effect == "home" else {})
                          | ({"level": i.params.get("level", 1.0)} if i.effect in ("uv", "fog") else {})
                          | ({"look": i.params.get("look"), "laser": i.params["laser"]} if i.effect == "laser" else {})
                          for n, i in enumerate(show.items)],
                "home_auto": home_plan(show.track), "home_own": show.track.get("home") != "follow", "home_looks": LOOKS,
                "contrast": show.track.get("contrast", CONTRAST),
                "energy": self._energy(path), **self._hearing(path, show),
                "allow": self.live.rig.allow,
                "lasers_blocked": sorted(key for key, f in self.live.rig.fixtures.items() if f.kind == "laser"
                                         and all(e.get("laser") != key for e in self.live.cal["lasers"]["approved"])),
                "changed": self._changed(path),
                "can_undo": bool(self.history.get(path)), "can_redo": bool(self.future.get(path)),
                "undo_take": self._take_steps(path) > 1,
                "clipboard": len(self.clipboard["items"]) if self.clipboard else 0,
                "recording": sorted(lane for p, lane in self.open if p == path),
                "keys": {k: {"group": a["group"], "kind": a["kind"], "label": a["label"]} | _swatch(a)
                         for k, a in ACTIONS.items()}}


    def _hearing(self, path: str, show: Show) -> dict:
        from .beats import load, shown
        known = bool(show.track.get("beats")) or load(self.live.analysis_dir, path, show.grid) is not None
        return {"sense": show.track.get("sense") or 0, "heard": known, "hits": shown(show.track, show.grid.seconds_per_bar)}

    def _lamps(self, item) -> list[str] | str:
        """The lamps a block works on, for the timeline's hatching ("*": a blackout, every lamp, always last)."""
        if item.effect == "blackout":
            return "*"
        if item.effect == "fade":
            return sorted(key for group in item.params["groups"] for key in LAMP_GROUPS[group])
        if item.effect == "home":
            return sorted(f"dom:{group}" for group in item.params["lamps"])
        if item.effect == "fragment":
            return sorted((load_fragment(item.params.get("fragment")) or {"lamps": {}})["lamps"])
        from .engine import _touched
        key = (item.effect, item.start_bar, item.end_bar, json.dumps(item.params, sort_keys=True, default=str))
        cache = self.__dict__.setdefault("_lamps_cache", {})   # ~1 ms a block: worked out once per block
        if key not in cache:
            span = item.end_bar - item.start_bar
            try:
                keys = set().union(*(_touched(item, self.live.rig, item.start_bar + f * span) for f in (0.0, 0.5, 0.97)))
            except Exception:                         # one odd block must never break the page
                keys = set()
            if len(cache) > 5000:
                cache.clear()
            cache[key] = sorted(keys)
        return cache[key]

    def _energy(self, path: str) -> dict | None:
        from .audio import load_energy
        from .vdj_db import find
        track = find(self.live.tracks, path)
        return load_energy(self.live.analysis_dir, track) if track is not None else None


def _swatch(action: dict) -> dict:
    """The distinct colours of a palette key, for drawing it on the page."""
    if action["effect"] != "palette":
        return {}
    side = "head_colors" if action["params"].get("target") == "heads" else "par_colors"
    return {"swatch": list(dict.fromkeys(action["params"][side]))[:3]}


def _same(a: str, b: str) -> bool:
    from .vdj_follow import same_track
    return same_track(a, b)
