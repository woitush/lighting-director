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
import hashlib
import re
import math
import os
from collections import OrderedDict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import Lock

from . import curve as curves
from .analysis import KINDS, Section, _manual_path, check_sections, save_manual, track_slug
from .effects import COBS, PARS
from .engine import CONTRAST, fade_level, fades_home
from .fragments import begin_later, load as load_fragment
from .home_show import GROUPS as HOME_GROUPS, LOOKS, TEMPOS, plan as home_plan, problem as home_problem
from .generate import part_params, put_block, remake, styles
from .mixer import GROUPS as LAMP_GROUPS
from .moves import CYCLES, MOTIONS, PHASES, POSITIONS, SIZES
from .palettes import PALETTES
from .settings import FOGS, LASERS, NAMES
from .show import BLINKS, FOG_MAX_SECONDS, HOLD_SECONDS, STROBE_MAX_HZ, Item, Show, by_agent, own_laser, own_strobe, patient, save_show, validate

DEFAULT_LANES = [{"name": "Rec 1", "group": "heads"}, {"name": "Rec 2", "group": "colors"},
                 {"name": "Rec 3", "group": "accents"}, {"name": "Rec 4", "group": "par_colors"},
                 {"name": "Laser", "group": "lasers"},
                 {"name": "UV i dym", "group": "fx"},
                 {"name": "Dom", "group": "home"},          # Hue, Govee and the strips (home_show.py): no keys
                 {"name": "Jasność", "group": "fade"}]      # par_colors: keys 1-8, colors: the heads' (A-K); fade: no keys
MIN_LENGTH = 1 / 16           # minimum for a key deliberately rounded to the beat grid
FADE_GROUPS = [*LAMP_GROUPS, "home"]      # what a "Jasność" block dims
UNDO_DEPTH = 50


def _move(label, position, motion="stop", cycle=2, size="medium", phase="together"):
    return {"group": "heads", "kind": "latch", "effect": "move", "label": label, "only": ["target"],
            "params": {"position": position, "motion": motion, "cycle": cycle, "step": False, "phase": phase,
                       "size": size, "level": 0.9, "color": "#ffffff"}}


def _palette(name, target):
    """A colour key: only the colour of one group of lamps (pars: keys 1-8, heads: keys A-K)."""
    return {"group": "par_colors" if target == "pars" else "colors", "kind": "latch", "effect": "palette",
            "label": name, "only": ["color"], "params": PALETTES[name] | {"palette": name, "target": target}}


MOVE_NAMES = {"center": "CENTER", "dj": "DJ", "crossed": "CROSSED", "up": "UP", "down": "DOWN", "fan": "WACHLARZ", "decenter": "NA ZEWNĄTRZ",
              "left": "LEWO", "right": "PRAWO"}
MOVE_NAMES |= {"cross_fan": "KRZYŻOWE WIĄZKI", "pillar_pairs": "PIONOWE SŁUPY"}
MOTION_NAMES = {"circle": "CIRCLE", "eight": "ÓSEMKA", "pan": "SKAN POZ.", "tilt": "SKAN PION", "wave": "FALA",
                "stagger_sweep": "PRZELOT PARAMI"}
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
    **{key: {"group": "accents", "kind": "hold", "effect": "hit", "label": f"błysk głowy {index}", "parallel": True,
             "params": {"fixtures": [f"head_{index}"], "color": "#ffffff", "level": 1.0, "single_head": f"head_{index}"}}
       for index, key in enumerate("op09", 1)},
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
    """How long a held key lasts at most, in bars: only so that a key whose release never came ends by itself."""
    return (FOG_MAX_SECONDS if effect == "fog" else HOLD_SECONDS) / grid.seconds_per_bar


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
        if p.get("curve"):
            return "Jasność, krzywa"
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
        self.open: dict[tuple[str, str], tuple] = {}   # (path, lane) -> item, mode, punch, key, latest end, minimum length
        self.history: dict[str, list] = {}             # what Cofnij goes back to, and what Ponów brings back
        self.future: dict[str, list] = {}
        self._future_kept: list = []
        self._before: dict[str, dict] = {}             # path -> its files before the change under way
        self._step: str | None = None                  # the track whose change was announced (_snapshot) and is not saved yet
        self.seen: dict[str, str | None] = {}          # path -> the version of the agent's proposal the page shows
        self.clipboard: dict | None = None             # copied blocks: items, their lanes' groups, the bar they count from
        self._director_previews: OrderedDict = OrderedDict()
        self._director_preview_lock = Lock()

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
        slot = f"{lane}\0{key}" if action.get("parallel") else lane
        if not math.isfinite(bar) or not math.isfinite(quantize) or not 0 <= quantize <= 4:
            raise EditorError("błędny czas lub siatka nagrania")
        if quantize:
            bar = 1.0 + round((bar - 1.0) * 4 / quantize) * quantize / 4
        if down and not 1 <= bar < self._end(show):
            raise EditorError("nagranie musi mieścić się w utworze")
        if not down:
            if action["kind"] == "hold":
                opened = self.open.get((path, slot))
                if opened and opened[3] == key and opened[0] in self.show(path).items:
                    self._close(path, slot, min(bar, punch[1]) if punch else bar)
            return None
        if punch and not punch[0] <= bar < punch[1]:
            return None
        self._snapshot(path, show, take)
        ended = (path, slot) in self.open
        if ended:
            self._close(path, slot, bar, save=False)
        end = punch[1] if punch else self._end(show)
        if action["kind"] == "hold":
            # Held from the first moment within the limits: a key never released (window lost focus,
            # program closed) cannot leave a long strobe, laser or blackout behind.
            cap = bar + _hold_bars(action["effect"], show.grid)
            end = min(end, cap)
        else:
            cap = float("inf")
        params = copy.deepcopy(action["params"])
        shortest = MIN_LENGTH if quantize else max(MIN_BARS, 0.045 / show.grid.seconds_per_bar)
        item = Item("reczne", action["effect"], bar, end,
                    params | {"lane": lane, "label": action["label"]}
                    | ({"only": action["only"]} if "only" in action else {}))
        refused = self._add(show, item, set(validate(show, self.live.rig)))
        if refused:
            self._cancel(path)
            if ended:
                self._save(path, show)              # the block before it did end here: the file must say so too
            raise EditorError(refused)
        self.open[(path, slot)] = (item, mode, punch, key, cap, shortest)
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

    def _close(self, path: str, slot: str, bar: float, save: bool = True) -> None:
        item, mode, punch, _, cap, shortest = self.open.pop((path, slot))
        show = self.show(path)
        if item not in show.items:                   # deleted or reloaded meanwhile
            return
        item.end_bar = min(max(bar, item.start_bar + shortest), cap)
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
            self._clear(show, item.params["lane"], item)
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
            if keep.params.get("single_head") and other.params.get("single_head") != keep.params["single_head"]:
                out.append(other)
                continue
            if other.start_bar < a:
                out.append(Item(other.layer, other.effect, other.start_bar, a, Editor._part(other, other.start_bar, a)))
            if other.end_bar > b:
                out.append(Item(other.layer, other.effect, b, other.end_bar, Editor._part(other, b, other.end_bar)))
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
        """A strobe or a laser the owner moves, stretches or cuts is theirs from now on, whoever made it; so is a block of
        an agent that they correct: the agent's next proposal does not take it away."""
        if by_agent(item) or item.effect == "strobe" and not own_strobe(item) or item.effect == "laser" and not own_laser(item):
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
            params["from"] = a if start == item.start_bar else round(fade_level(item, start), 6)
            params["to"] = b if end == item.end_bar else round(fade_level(item, end), 6)
        if params.get("curve"):
            length = item.end_bar - item.start_bar
            params["curve"] = curves.part(params["curve"], (start - item.start_bar) / length, (end - item.start_bar) / length)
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
                    or (other.effect == "stage_scene") != (item.effect == "stage_scene") \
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
        params = self._fade_params(level_from, level_to, FADE_GROUPS if groups is None else groups)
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
            s, e = item.start_bar, item.end_bar
            left, right = max(a, s), min(b, e)
            for start, end, lamps in ((s, left, groups), (left, right, [g for g in groups if g != group]), (right, e, groups)):
                if lamps and end - start >= MIN_BARS - 1e-9:
                    out.append(Item(item.layer, "fade", start, end,
                                    Editor._part(item, start, end) | {"groups": list(lamps), "home": fades_home(item)}))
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
                                   p["to"] if level_to is None else level_to,
                                   [*p["groups"], *["home"] * fades_home(item)] if groups is None else groups)
        self._snapshot(path, show)
        p.update(params)
        if level_from is not None or level_to is not None:
            p.pop("curve", None)                      # straight again, from this level to that one
        self._taken(item)
        self._save(path, show)

    @staticmethod
    def _fade_params(a, b, groups) -> dict:
        for value in (a, b):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise EditorError("jasność: od 0 do 100%")
        if not isinstance(groups, list) or not groups or any(g not in FADE_GROUPS for g in groups):
            raise EditorError("wybierz co najmniej jedne lampy: głowy, PAR-y, COB albo Dom")
        return {"from": round(float(a), 3), "to": round(float(b), 3), "groups": [g for g in FADE_GROUPS if g in groups], "home": "home" in groups}

    def tune(self, path: str, index: int, changes: dict) -> None:
        """What a block may have: "curve" (its strength from start to end; None: even); a strobe or a flash also "hz",
        "color", "lamps"; a laser "blink" (in bars; None: steady) and "laser"; a movement "move"; a colour block "colors"."""
        show = self.show(path)
        item = show.items[self._index(show, index)]
        allowed = {"strobe": ("curve", "hz", "color", "lamps", "timing"), "hit": ("curve", "color", "lamps"),
                   "laser": ("blink", "laser", "look", "laser_only", "dark_lead"), "move": ("curve", "move", "gobo"),
                   "spot": ("gobo",), "circle": ("gobo",),
                   "palette": ("curve", "colors")}.get(item.effect, ("curve",) if item.effect in curves.EFFECTS else ())
        if item.layer == "auto" and item.effect not in ("strobe", "laser", "hit"):
            raise EditorError("to gra automat: krzywą jego jasności daje klocek na ścieżce Jasność")
        if not changes or any(k not in allowed for k in changes):
            raise EditorError("tego nie da się ustawić w tym klocku")
        plain = {k: v for k, v in changes.items() if k in ("curve", "hz", "blink", "color", "laser")}
        params = {k: v for k, v in (item.params | copy.deepcopy(plain)).items() if v is not None or k not in plain}
        params |= self._tuned(item, changes)
        if changes.get("curve") is not None and (wrong := curves.problem(changes["curve"])):
            raise EditorError(wrong)
        if "hz" in changes and not 1 <= self._number(changes["hz"], "tempo stroboskopu") <= STROBE_MAX_HZ:
            raise EditorError(f"stroboskop: od 1 do {STROBE_MAX_HZ:g} błysków na sekundę")
        heard = None
        if "timing" in changes:
            timing = changes["timing"]
            if timing not in ("hz", "music"):
                raise EditorError("strobo: do muzyki albo stałe Hz")
            if timing == "music":
                from .beats import load
                heard = show.track.get("beats") or load(self.live.analysis_dir, path, show.grid)
                if heard is None:
                    self.live.read_audio(path)
                    raise EditorError("Trwa analiza dźwięku. Włącz „Do muzyki”, gdy skończy się ładowanie.")
                params["timing"] = timing
            else:
                params["timing"] = "hz"
        if changes.get("blink") is not None and changes["blink"] not in BLINKS:
            raise EditorError("miganie lasera: od 2 taktów do 1/16 taktu")
        if "look" in changes:
            from .optics import laser_presets
            look = changes["look"]
            if look is not None and look not in [p["id"] for p in laser_presets(self.live.cal, params["laser"])]:
                raise EditorError("wybierz zapisany preset tego lasera")
            params["look"] = look
        if "laser_only" in changes:
            if type(changes["laser_only"]) is not bool:
                raise EditorError("Tylko lasery: włącz lub wyłącz")
            if changes["laser_only"]:
                params["laser_only"] = True
            else:
                params.pop("laser_only", None)
        if "dark_lead" in changes:
            lead = changes["dark_lead"]
            if type(lead) is not int or lead not in (0, 1, 2, 4):
                raise EditorError("wygaszenie przed laserem: od razu albo 1, 2 lub 4 sekundy wcześniej")
            params["dark_lead"] = lead
        if "gobo" in changes:
            from .optics import GOBOS
            gobo = "open" if changes["gobo"] is None else changes["gobo"]
            if not isinstance(gobo, str) or gobo not in GOBOS:
                raise EditorError("wybierz wzór gobo")
            params["gobo"] = gobo
        if item.effect == "fade" and params.get("curve"):
            params |= {"from": round(params["curve"][0][1], 3), "to": round(params["curve"][-1][1], 3)}
        self._snapshot(path, show)
        if heard is not None:
            show.track["beats"] = heard
        item.params = params
        self._taken(item)
        self._save(path, show)

    def _tuned(self, item: Item, changes: dict) -> dict:
        """The rest of `tune`: what is kept in the block in another way than the page says it."""
        colour = lambda c: isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)
        out = {}
        if "color" in changes and not colour(changes["color"]):
            raise EditorError("zły kolor")
        if "lamps" in changes:
            groups = changes["lamps"]
            if not isinstance(groups, list) or not groups or any(g not in LAMP_GROUPS for g in groups):
                raise EditorError("wybierz co najmniej jedne lampy: głowy, PAR-y albo COB")
            existing_heads = [key for key in item.params["fixtures"] if key in LAMP_GROUPS["heads"]]
            out["fixtures"] = [key for g in LAMP_GROUPS if g in groups for key in (
                existing_heads if g == "heads" and len(existing_heads) == 1 else LAMP_GROUPS[g])]
        if "laser" in changes:
            fixture = self.live.rig.fixtures.get(changes["laser"]) if isinstance(changes["laser"], str) else None
            if fixture is None or fixture.kind != "laser":
                raise EditorError("nie ma takiego lasera")
            out["label"] = NAMES.get(changes["laser"], changes["laser"])
            if changes["laser"] != item.params["laser"]:
                out["look"] = None
        if "colors" in changes:
            wanted = changes["colors"]
            if not isinstance(wanted, list) or not 1 <= len(wanted) <= 4 or not all(colour(c) for c in wanted):
                raise EditorError("kolory klocka: od jednego do czterech")
            out |= {"par_colors": [wanted[n % len(wanted)] for n in range(len(LAMP_GROUPS["pars"]))],
                    "head_colors": [wanted[n % len(wanted)] for n in range(len(LAMP_GROUPS["heads"]))],
                    "palette": "własne", "label": "własne kolory"}
        if "move" in changes:
            from .moves import check
            wanted = changes["move"]
            if not isinstance(wanted, dict) or not wanted or any(k not in ("position", "motion", "cycle", "size", "phase") for k in wanted):
                raise EditorError("ruch głów: pozycja, ruch, tempo, wielkość albo kolejność")
            try:
                check({k: item.params[k] for k in ("position", "motion", "cycle", "step", "phase", "size", "level", "color") if k in item.params} | wanted)
            except ValueError as error:
                raise EditorError(str(error))
            full = item.params | wanted
            out |= wanted | {"label": MOVE_NAMES[full["position"]] + (f" + {MOTION_NAMES[full['motion']]}" if full["motion"] != "stop" else "")}
        return out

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
        """Change a block for the home lamps: "look", "lamps", "colors" (None: the show's), "level", "tempo" (None: its own)."""
        show = self.show(path)
        item = show.items[self._index(show, index)]
        if item.effect != "home":
            raise EditorError("to nie jest klocek świateł domowych")
        changes = {k: v for k, v in changes.items() if k in ("look", "lamps", "colors", "level", "tempo")}
        if not changes:
            raise EditorError("nic do zmiany: podaj efekt, światła, kolory, tempo albo jasność")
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
        if "director_scope" in show.items[index].params:
            raise EditorError("ten klocek pochodzi z korekty odcinka. Użyj „Wariant odcinka” lub „Dostosuj drop” w sekcji")
        return index

    def hear_sections(self, path: str) -> None:
        """The parts worked out again from the sound of the track."""
        from .analysis import heard_sections
        from .audio import load_energy
        from .vdj_db import find
        track = find(self.live.tracks, path)
        energy = load_energy(self.live.analysis_dir, track) if track is not None else None
        if energy is None:
            self.live.read_audio(path)
            raise EditorError("dopiero słucham tego utworu: spróbuj za kilka sekund")
        sections = heard_sections(track, energy)
        if not sections:
            raise EditorError("w tym utworze nie słychać wyraźnej przerwy w basie: sekcje zostają, jak były")
        self.set_sections(path, sections)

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

    def set_dynamics(self, path: str, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise EditorError("wybierz, czy włączyć reżyserię dynamiki")
        show = self.show(path)
        if (show.track.get("staged_dynamics") is True) != enabled:
            self._regenerate(path, self._sections(show), None, dynamics=enabled)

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

    def _director_range(self, show: Show, start, end) -> tuple[float, float]:
        a = round(self._number(start, "początek odcinka") * 16) / 16
        b = round(self._number(end, "koniec odcinka") * 16) / 16
        if not 1 <= a < b <= self._end(show):
            raise EditorError("wybierz odcinek między pierwszym i ostatnim taktem")
        return a, b

    def _director_save(self, path: str, show: Show, changed: Show, sections=None) -> None:
        if any(p == path for p, _ in self.open):
            raise EditorError("najpierw zakończ otwarte nagranie")
        errors = set(validate(changed, self.live.rig)) - set(validate(show, self.live.rig))
        if errors:
            raise EditorError(sorted(errors)[0])
        self._snapshot(path, show)
        track = dict(changed.track)
        show.items[:] = changed.items
        show.track.clear()
        show.track.update(track)
        self._save(path, show)
        if sections is not None:
            try:
                save_manual(self.live.analysis_dir, path, sections)
            except OSError as error:
                self.undo(path)
                self.future[path] = self._future_kept
                raise EditorError(not_saved(error)) from error

    def director_pin(self, path: str, data: dict) -> dict:
        from .director import PIN_FIELD, keys_for
        show = self.show(path)
        a, b = self._director_range(show, data.get("start"), data.get("end"))
        group = data.get("group", "scene")
        keys_for(self.live.rig, group)
        entry = {"start": a, "end": b, "group": group}
        pins = list(show.track.get(PIN_FIELD, []))
        remove = data.get("remove", False) is True
        was = data.get("was")
        if was is not None:
            if was not in pins:
                raise EditorError("tego przypięcia już nie ma")
            pins.remove(was)
        if remove:
            if entry in pins:
                pins.remove(entry)
            elif was is None:
                raise EditorError("tego przypięcia już nie ma")
        elif entry not in pins:
            pins.append(entry)
        if len(pins) > 64:
            raise EditorError("w jednym utworze mieszczą się 64 przypięcia")
        if pins != show.track.get(PIN_FIELD, []):
            self._director_save(path, show, Show(show.track | {PIN_FIELD: pins}, show.grid, list(show.items)))
        return {"pins": pins}

    @staticmethod
    def _director_token(show: Show, changed: Show, revisions=()) -> str:
        def pack(value):
            return {"track": value.track, "items": [asdict(item) for item in value.items]}
        raw = json.dumps([pack(show), pack(changed), revisions], sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _director_compare(self, path: str, data: dict, show: Show, changed: Show, *, sections=None, revisions=(), **extra) -> dict:
        action = data.get("action", "preview")
        token = self._director_token(show, changed, revisions)
        if action == "apply":
            if data.get("token") != token:
                raise EditorError("pokaz lub ustawienia się zmieniły. Obejrzyj świeży podgląd")
            self._director_save(path, show, changed, sections)
            with self._director_preview_lock:
                self._director_previews.pop((path, token), None)
            return extra
        if action != "preview":
            raise EditorError("najpierw obejrzyj wariant, potem go przyjmij")
        errors = set(validate(changed, self.live.rig)) - set(validate(show, self.live.rig))
        if errors:
            raise EditorError(sorted(errors)[0])
        bar = self._number(data.get("bar"), "miejsce podglądu")
        if not 1 <= bar < self._end(show):
            raise EditorError("podgląd musi mieścić się w utworze")

        frames = {"before": self._director_frame(show, bar), "after": self._director_frame(changed, bar)}
        with self._director_preview_lock:
            key = path, token
            self._director_previews[key] = (copy.deepcopy(show), copy.deepcopy(changed))
            self._director_previews.move_to_end(key)
            if len(self._director_previews) > 4:
                self._director_previews.popitem(last=False)
        return {"token": token, "bar": bar, **frames, **extra}

    def _director_frame(self, show, bar):
        import base64
        from .engine import render, to_dmx

        states = render(show, self.live.rig, show.grid.seconds_at(bar))
        home = self.live.home_show.shine(show, bar)
        return {"dmx": base64.b64encode(to_dmx(states, self.live.rig, self.live.sim_cal)).decode(),
                **self.live.preview_ambient(states, home)}

    def director_preview(self, path: str, token: str, which: str, bar: float) -> dict:
        """Render either isolated snapshot at the caller's playback position."""
        if which not in ("before", "after"):
            raise EditorError("wybierz obecny pokaz albo nowy wariant")
        with self._director_preview_lock:
            pair = self._director_previews.get((path, token))
        if pair is None:
            raise EditorError("podgląd wygasł. Kliknij Porównaj ponownie")
        bar = self._number(bar, "miejsce podglądu")
        show = pair[which == "after"]
        if not 1 <= bar < self._end(show):
            raise EditorError("podgląd musi mieścić się w utworze")
        return {"bar": bar, **self._director_frame(show, bar)}

    def director_variant(self, path: str, data: dict) -> dict:
        from .director import local_change
        show = self.show(path)
        a, b = self._director_range(show, data.get("start"), data.get("end"))
        group = data.get("group", "scene")
        style = data.get("style")
        if style not in [*styles(), *(show.track.get("presets") or {})]:
            raise EditorError("wybierz znany styl wariantu")
        sections = self._sections(show)
        if not sections:
            raise EditorError("ten pokaz nie ma sekcji")
        start, end = max(1, math.floor(a)), min(sections[-1].end_bar, math.ceil(b))
        blocks = put_block(show.track.get("style_blocks") or [], {"start_bar": start, "end_bar": end, "style": style})
        fresh = remake(show, sections, self.live.rig, self.live.autoloops.bank, blocks=blocks)
        # A local variant is represented by scoped blocks, not a whole-track style change.
        generated = Show(dict(show.track), show.grid, fresh.items)
        changed = local_change(show, generated, self.live.rig, a, b, group)
        return self._director_compare(path, data, show, changed)

    def director_drop(self, path: str, data: dict) -> dict:
        from .director import local_change
        show = self.show(path)
        sections = self._sections(show)
        start = math.floor(self._number(data.get("start"), "początek dropu") + 0.5)
        length = math.floor(self._number(data.get("length", 8), "długość dropu") + 0.5)
        end = start + length
        if not sections or not 1 <= start < end <= sections[-1].end_bar:
            raise EditorError("drop musi mieć co najmniej takt i mieścić się w utworze")
        old_start = data.get("old_start")
        if old_start is not None:
            old_start = self._number(old_start, "poprzedni początek dropu")
        old = next((s for s in sections if s.kind == "drop" and s.start_bar == old_start), None)
        if old_start is not None and old is None:
            raise EditorError("tego dropu już nie ma")
        if any(s.kind == "drop" and s is not old and s.start_bar < end and start < s.end_bar for s in sections):
            raise EditorError("wybrany odcinek nachodzi na inny drop")
        affected = [s for s in sections if s.start_bar < end and start < s.end_bar or s is old]
        if len(affected) > (3 if old else 1):
            raise EditorError("skróć odcinek, żeby zachować sąsiednie sekcje")
        if old is not None and (start > old.end_bar or end < old.start_bar):
            raise EditorError("przenieś drop bliżej jego obecnego miejsca")
        new = []
        for index, s in enumerate(sections):
            if s is old:
                if s.start_bar < start:
                    prior = sections[index - 1].kind if index else "groove"
                    new.append(Section("groove" if prior == "drop" else prior, s.start_bar, min(start, s.end_bar)))
                if end < s.end_bar:
                    following = sections[index + 1].kind if index + 1 < len(sections) else "groove"
                    new.append(Section("groove" if following == "drop" else following, max(end, s.start_bar), s.end_bar))
            elif s not in affected:
                new.append(s)
            else:
                if s.start_bar < start:
                    new.append(Section(s.kind, s.start_bar, start))
                if end < s.end_bar:
                    new.append(Section(s.kind, end, s.end_bar))
        new.append(Section("drop", start, end))
        new.sort(key=lambda s: s.start_bar)
        check_sections(new)
        # The marker is a whole bar; the amount of surrounding light to redecorate can be finer.
        before = self._number(data.get("before", 1), "odcinek przed dropem")
        after = self._number(data.get("after", 2), "odcinek po wejściu")
        if not 0 <= before <= 8 or not 0.25 <= after <= 16:
            raise EditorError("przed dropem: od 0 do 8 taktów, po wejściu: od 1/4 do 16")
        fresh = remake(show, new, self.live.rig, self.live.autoloops.bank)
        new_sections = list(fresh.track["sections"])
        a, b = max(1, start - before), min(end, start + after)
        previous = (max(1, old.start_bar - max(1, before)), min(old.end_bar, old.start_bar + max(1, after)), old.start_bar) if old and old.start_bar != start else None
        if show.track.get("staged_dynamics") is True:
            local_before = max(4, before)
            a = max(1, start - local_before)
            if previous is not None:
                previous = (max(1, old.start_bar - local_before), previous[1], previous[2])
        windows = [[a, b], *([list(previous[:2])] if previous else [])]
        track = show.track | {"sections": new_sections,
                              "director_home_sections": show.track.get("director_home_sections", show.track["sections"]),
                              "director_beat_sections": [*show.track.get("director_beat_sections", []),
                                                         [windows, new_sections]]}
        if old is not None and old.start_bar != start and track.get("reprise_links"):
            # A local marker edit should not reshape distant drops just to maintain a link.
            groups = [[x for x in group if x != old.start_bar] for group in track["reprise_links"]]
            track["reprise_links"] = [group for group in groups if len(group) >= 2]
        changed = local_change(show, Show(track, show.grid, fresh.items), self.live.rig,
                               a, b, "scene", previous=previous)
        # The automation's lasers belong to the drop: they go where it goes. The owner's own stay where he put them.
        low, high = min(start, old.start_bar if old else start), max(end, old.end_bar if old else end)
        here = lambda i: i.layer == "auto" and i.effect == "laser" and not own_laser(i) and low <= i.start_bar < high
        changed = Show(changed.track, changed.grid, [i for i in changed.items if not here(i)] + [i for i in fresh.items if here(i)])
        return self._director_compare(path, data, show, changed, sections=new, start=start, end=end)

    def director_reprises(self, path: str, data: dict) -> dict:
        from .hearing import load_heard
        from .reprises import stage_reprises
        from .vdj_db import find
        show = self.show(path)
        track = find(self.live.tracks, path)
        heard = load_heard(self.live.analysis_dir, track) if track is not None else None
        if heard is None:
            if track is not None and self.live.read_melody(path) == "pending":
                return {"pending": True}
            raise EditorError("nie udało się odczytać melodii. Sprawdź dostęp do utworu")
        changed, groups = stage_reprises(show, heard)
        if not groups:
            raise EditorError("brak podobnych dropów z automatyką dostępną do zmiany")
        return self._director_compare(path, data, show, changed, groups=groups)

    def director_link(self, path: str, data: dict) -> dict:
        from .reprises import linked_reprises

        show = self.show(path)
        drops = data.get("drops")
        if not isinstance(drops, list) or not 2 <= len(drops) <= len(show.track.get("sections", [])):
            raise EditorError("zaznacz co najmniej dwa dropy")
        starts = {self._number(value, "początek dropu") for value in drops}
        available = {section.start_bar for section in self._sections(show) if section.kind == "drop"}
        if len(starts) < 2 or not starts <= available:
            raise EditorError("zaznacz co najmniej dwa różne dropy z tego pokazu")
        changed, groups = linked_reprises(show, starts)
        return self._director_compare(path, data, show, changed, groups=groups)

    def _transition_file(self) -> Path:
        return Path(self.live.shows_dir).parent / "szablony-przejsc.json"

    def transition_templates(self) -> dict:
        from . import transition_templates as templates

        return {"templates": [templates.summary(t) for t in templates.read(self._transition_file())]}

    def _transition_range(self, show: Show, data: dict) -> tuple[float, float, float]:
        start, drop, end = (self._number(data.get(key), label) for key, label in
                            (("start", "początek"), ("drop", "wejście dropu"), ("end", "koniec")))
        self._inside(show, start, end)
        if drop - start < MIN_BARS or end - drop < MIN_BARS:
            raise EditorError("wejście dropu musi być między początkiem i końcem przejścia")
        return start, drop, end

    def save_transition_template(self, path: str, data: dict) -> dict:
        from . import transition_templates as templates

        show = self.show(path)
        if any(_same(p, path) for p, _ in self.open):
            raise EditorError("najpierw zakończ otwarte nagranie")
        start, drop, end = self._transition_range(show, data)
        template, skipped = templates.capture(show, self.live.rig, data.get("name"), start, drop, end, self._part)
        file = self._transition_file()
        saved = templates.read(file)
        if any(t["name"].casefold() == template["name"].casefold() for t in saved):
            raise EditorError("szablon o tej nazwie już istnieje")
        _write(file, json.dumps({"version": 1, "templates": [*saved, template]}, ensure_ascii=False, indent=1) + "\n")
        return {"template": templates.summary(template), "skipped": skipped}

    def apply_transition_template(self, path: str, data: dict) -> dict:
        from . import transition_templates as templates

        show = self.show(path)
        if any(lane.get("solo") for lane in show.track["lanes"]):
            raise EditorError("wyłącz Solo ścieżek, żeby zobaczyć pełne przejście")
        start, drop, end = self._transition_range(show, data)
        template = next((t for t in templates.read(self._transition_file()) if t["id"] == data.get("template")), None)
        if template is None:
            raise EditorError("wybierz zapisany szablon przejścia")
        changed, inserted, skipped, missing = templates.fit(template, show, self.live.rig, start, drop, end, self._part,
                                                             MIN_BARS, DEFAULT_LANES)
        if not inserted:
            if missing:
                raise EditorError("brakuje pasujących fragmentów SoundSwitcha z tego szablonu")
            raise EditorError("brak miejsca na klocki szablonu w tym zakresie: chronią go istniejące klocki lub przypięcia")
        # A separately edited fragment would show different light from the approved frame.
        return self._director_compare(path, data, show, changed, revisions=templates.fragment_revisions(template["items"]),
                                      inserted=inserted, skipped=skipped, missing=missing)

    @staticmethod
    def _sections(show: Show) -> list[Section]:
        return [Section(s["kind"], s["start_bar"], s["end_bar"]) for s in show.track.get("sections", [])]

    def _regenerate(self, path: str, sections: list[Section], style: str | None, blocks: list[dict] | None = None,
                    refresh=(), *, dynamics: bool | None = None) -> None:
        show = self.show(path)
        self._snapshot(path, show)
        style = style or show.track.get("style", "bigroom")
        if style not in [*styles(), *(show.track.get("presets") or {})]:
            style = "bigroom"
        try:
            source = show if dynamics is None else Show(show.track | {"staged_dynamics": dynamics}, show.grid, show.items)
            fresh = remake(source, sections, self.live.rig, self.live.autoloops.bank, style, blocks, refresh)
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
        from .optics import GOBOS, gobo_value, laser_presets
        now, own = everything(), show.track.get("presets") or {}
        return {"presets": list(now), "presets_changed": [n for n, spec in own.items() if now.get(n, spec) != spec],
                "path": path, "name": Path(path.replace("\\", "/")).name, "bpm": round(show.grid.bpm, 2),
                "first_beat": show.grid.first_beat, "heard_grid": self.live.music.about(path) if self.live.music else None, "bars": bars, "style": show.track.get("style"),
                "styles": styles(), "style_blocks": show.track.get("style_blocks") or [], "sections": show.track.get("sections", []),
                "director_pins": show.track.get("director_pins", []), "staged_dynamics": show.track.get("staged_dynamics") is True,
                "reprise_links": show.track.get("reprise_links", []),
                "lanes": show.track["lanes"], "auto_mute": bool(show.track.get("auto_mute")),
                "items": [{"id": n, "layer": i.layer, "effect": i.effect, "start": i.start_bar, "end": i.end_bar,
                           "lane": i.params.get("lane", "AUTO" if i.layer == "auto" else None), "label": _label(i),
                           "solo": bool(i.params.get("solo")), "gain": i.params.get("gain", 1.0),
                           "own": i.layer == "reczne" and bool(i.params.get("only")),
                           "lamps": self._lamps(i)}
                          | ({"director_scope": i.params["director_scope"]} if "director_scope" in i.params else {})
                          | ({"curve": i.params["curve"]} if i.params.get("curve") else {})
                          | ({"curved": True} if i.effect in curves.EFFECTS and (i.layer != "auto" or i.effect in ("strobe", "hit")) else {})
                          | ({"from": i.params["from"], "to": i.params["to"], "groups": [g for g in FADE_GROUPS if g in i.params["groups"] or g == "home" and fades_home(i)]}
                             if i.effect == "fade" else {})
                          | ({"hz": i.params.get("hz", 8.0), "timing": i.params.get(
                              "timing", "music" if i.layer == "auto" and show.track.get("auto_strobe_music") else "hz")}
                             if i.effect == "strobe" else {})
                          | ({"color": i.params.get("color") or "#ffffff", "on": [g for g, keys in LAMP_GROUPS.items() if set(keys) & set(i.params["fixtures"])],
                              "one_head": i.params["fixtures"][0] if len(i.params["fixtures"]) == 1
                              and i.params["fixtures"][0] in LAMP_GROUPS["heads"] else None}
                             if i.effect in ("strobe", "hit") else {})
                          | ({"move": {k: i.params.get(k, d) for k, d in (("position", "center"), ("motion", "stop"), ("cycle", 2), ("size", "medium"), ("phase", "together"))}}
                             if i.effect == "move" and i.layer != "auto" else {})
                          | ({"swatch": list(dict.fromkeys(i.params["head_colors" if i.params.get("target") == "heads" else "par_colors"]))[:4]}
                             if i.effect == "palette" and i.layer != "auto" and {"par_colors", "head_colors"} <= set(i.params) else {})
                          | ({"look": i.params["look"], "groups": i.params["lamps"], "colors": i.params.get("colors"),
                              "level": i.params.get("level", 1.0), "tempo": i.params.get("tempo")} if i.effect == "home" else {})
                          | ({"level": i.params.get("level", 1.0)} if i.effect in ("uv", "fog") else {})
                          | ({"look": i.params.get("look"), "laser": i.params["laser"], "blink": i.params.get("blink"),
                              "laser_only": i.params.get("laser_only") is True,
                              "dark_lead": i.params.get("dark_lead", 0)} if i.effect == "laser" else {})
                          | ({"gobo": i.params.get("gobo", "open")} if i.effect in ("move", "spot", "circle") else {})
                          for n, i in enumerate(show.items)],
                "home_auto": home_plan(show.track), "home_own": show.track.get("home") != "follow", "home_looks": LOOKS, "home_tempos": TEMPOS, "blinks": BLINKS, "blink_tried": sorted(e["laser"] for e in self.live.cal["lasers"]["approved"] if e.get("off_channel")),
                "moves": {"position": POSITIONS, "motion": MOTIONS, "cycle": CYCLES, "size": list(SIZES), "phase": PHASES},
                "gobos": [{"id": key, "name": label, "physical": key == "open" or gobo_value(self.live.cal, key) is not None}
                          for key, label in GOBOS.items()],
                "laser_presets": {key: laser_presets(self.live.cal, key) for key, f in self.live.rig.fixtures.items() if f.kind == "laser"},
                "contrast": show.track.get("contrast", CONTRAST),
                "energy": self._energy(path), **self._hearing(path, show),
                "allow": self.live.rig.allow,
                "lasers_blocked": sorted(key for key, f in self.live.rig.fixtures.items() if f.kind == "laser"
                                         and all(e.get("laser") != key for e in self.live.cal["lasers"]["approved"])),
                "changed": self._changed(path),
                "can_undo": bool(self.history.get(path)), "can_redo": bool(self.future.get(path)),
                "undo_take": self._take_steps(path) > 1,
                "clipboard": len(self.clipboard["items"]) if self.clipboard else 0,
                "recording": sorted({entry[0].params["lane"] for (p, _), entry in self.open.items() if p == path}),
                "keys": {k: {"group": a["group"], "kind": a["kind"], "label": a["label"]} | _swatch(a)
                         for k, a in ACTIONS.items()}}


    def _hearing(self, path: str, show: Show) -> dict:
        from .beats import load, shown
        measured = show.track.get("beats") or load(self.live.analysis_dir, path, show.grid) or {}
        known = bool(measured)
        return {"sense": show.track.get("sense") or 0, "heard": known, "hits": shown(show.track, show.grid.seconds_per_bar),
                "wave_stops": measured.get("stop", [])}

    def _lamps(self, item) -> list[str] | str:
        """The lamps a block works on, for the timeline's hatching ("*": a blackout, every lamp, always last)."""
        if item.effect == "blackout":
            return "*"
        if item.effect == "fade":
            return sorted([key for group in item.params["groups"] for key in LAMP_GROUPS.get(group, ())] + ["dom"] * fades_home(item))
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
