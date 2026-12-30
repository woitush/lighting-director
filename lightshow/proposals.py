"""Track library for an agent: read tracks and shows, write proposals next to your show.

A proposal is a whole show saved as `<slug>.proposal.json` beside your own
`<slug>.json`. It is never written over your show or your corrected sections:
you preview it in the simulator and accept or reject it in the editor.
Every proposal passes the same safety check as any show.
"""

from __future__ import annotations

import copy
from contextlib import nullcontext
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from . import agent_words
from .analysis import Section, _manual_path, check_sections, load_sections, track_slug
from dataclasses import fields
import hashlib
import shutil

from .effects import EFFECTS, Ctx, FixtureState
from .generate import generate, remake, styles
from .minutes import Placer, is_time
from .show import STROBE_MAX_SECONDS, STROBE_MIN_GAP_BARS, Item, Show, by_agent, decode_show, load_show, save_show, validate
from .vdj_db import find

AGENT_LANE = {"name": "Agent", "group": "agent"}
AGENT_EFFECTS = tuple(agent_words.EFFECTS)              # no lasers, no fog
MOST_ITEMS, HIT_BARS = 120, 1
STATE_FIELDS = {f.name for f in fields(FixtureState)}


class Library:
    def __init__(self, tracks: dict, shows_dir: Path, analysis_dir: Path, rig, bank: dict):
        self.tracks, self.shows_dir, self.analysis_dir = tracks, Path(shows_dir), Path(analysis_dir)
        self.rig, self.bank = rig, bank

    # ---- files
    def _canon(self, path: str) -> str:
        """The path as the VirtualDJ database has it, so a cut or mangled path finds the same files."""
        track = find(self.tracks, path)
        return track.path if track is not None and track.path else path

    def _fingerprint(self, path: str) -> str:
        saved = self._saved(path)
        return hashlib.sha1(saved.read_bytes()).hexdigest() if saved.is_file() else "generated"

    def _saved(self, path: str) -> Path:
        return self.shows_dir / f"{track_slug(path)}.json"

    def _proposal(self, path: str) -> Path:
        return self.shows_dir / f"{track_slug(path)}.proposal.json"

    def _track(self, path: str):
        track = find(self.tracks, path)
        if track is None:
            raise ValueError("nie znam tego utworu (brak siatki rytmu w bazie VirtualDJ)")
        return track

    # ---- reading
    def list_tracks(self, query: str = "", limit: int = 40) -> list[dict]:
        q = query.lower()
        out = []
        for key, track in self.tracks.items():
            if q in key:
                out.append({"path": track.path or key, "name": Path((track.path or key).replace("\\", "/")).name,
                            "bpm": round(track.grid.bpm, 1), "breaks": len(track.breaks),
                            "saved": self._saved(track.path or key).is_file()})
                if len(out) >= limit:
                    break
        return out

    def current_show(self, path: str) -> Show:
        path = self._canon(path)
        if self._saved(path).is_file():
            return load_show(self._saved(path))
        track = self._track(path)
        from .audio import load_energy
        sections = load_sections(self.analysis_dir, path, track, load_energy(self.analysis_dir, track))
        show = generate(path, sections, track.grid, self.rig, self.bank)
        from . import beats
        heard = beats.load(self.analysis_dir, path, track.grid)
        if heard is not None:                          # like the program does: an accepted show goes on hearing the kicks
            show.track |= {"sense": beats.DEFAULT, "beats": heard, "auto_strobe_music": True}
        from .dynamics import plan
        plan(show, self.rig)
        return show

    def describe(self, path: str) -> dict:
        path = self._canon(path)
        show = self.current_show(path)
        lanes: dict[str, int] = {}
        for item in show.items:
            lane = item.params.get("lane", "AUTO" if item.layer == "auto" else "?")
            lanes[lane] = lanes.get(lane, 0) + 1
        return {"path": path, "name": Path(path.replace("\\", "/")).name, "bpm": round(show.grid.bpm, 2),
                "first_beat": show.grid.first_beat, "style": show.track.get("style"),
                "sections": show.track.get("sections", []), "items_per_lane": lanes,
                "saved": self._saved(path).is_file(), "proposal": self.proposal(path),
                "energy_per_bar": self._energy_per_bar(path)}

    def _energy_per_bar(self, path: str) -> list[float] | None:
        """Bass/kick strength per bar (0..1), if the audio has been read."""
        from .audio import load_energy, per_bar
        track = find(self.tracks, path)
        energy = load_energy(self.analysis_dir, track) if track is not None else None
        return per_bar(energy) if energy else None

    def proposal(self, path: str) -> dict | None:
        """What is known about the waiting proposal; "version" tells it from the one before and the one after."""
        found = self.review_proposal(path)
        return found[1] if found else None

    def proposal_show(self, path: str) -> Show | None:
        target = self._proposal(self._canon(path))
        return load_show(target) if target.is_file() else None

    def review_proposal(self, path: str) -> tuple[Show, dict] | None:
        """One snapshot: the preview version always describes the exact bytes that were read."""
        try:
            raw = self._proposal(self._canon(path)).read_bytes()
        except FileNotFoundError:
            return None
        show = decode_show(json.loads(raw.decode("utf-8")))
        info = show.track.get("proposal")
        if not isinstance(info, dict):
            raise ValueError("plik propozycji nie zawiera danych o wersji")
        return show, info | {"version": hashlib.sha1(raw).hexdigest()[:12]}

    def review_show(self, path: str, version: str) -> Show:
        self._track(path)
        if version == "original":
            return self.current_show(path)
        found = self.review_proposal(path)
        if found is None or found[1]["version"] != version:
            raise ValueError("propozycja się zmieniła. Odśwież przegląd playlisty")
        return found[0]

    # ---- writing a proposal
    def propose(self, path: str, note: str = "", style: str | None = None, sections: list | None = None,
                items: list | None = None, loops: list | None = None, contrast: float | None = None,
                style_blocks: list | None = None) -> dict:
        """A proposal for a track: another style, corrected sections, other autoloops ({"start_bar", "loop"} for the
        automatic block that starts there, with "end_bar" for all that start before it), extra items. Items given
        here replace what the agent added earlier; they may not lie over the owner's own blocks. A bar may be written
        as a time of the file, "1:32"; `placed` in the answer says which bars the times became."""
        path = self._canon(path)
        base = self._fingerprint(path)
        show = copy.deepcopy(self.current_show(path))
        place = Placer(show.grid, max((s["end_bar"] for s in show.track.get("sections", [])), default=0))
        try:
            sections, style_blocks, items = place.bars(sections, 1), place.bars(style_blocks, 1), place.bars(items, 0.25)
        except ValueError as error:
            return {"ok": False, "errors": [str(error)]}
        errors: list[str] = []
        if style is not None and style not in styles():
            errors.append(f"nieznany styl „{style}”, dostępne: {', '.join(styles())}")
        if contrast is not None and (isinstance(contrast, bool) or not isinstance(contrast, (int, float)) or not 0 <= contrast <= 1):
            errors.append("contrast: a number from 0 to 1")
            contrast = None
        new_sections = None
        if sections is not None:
            try:
                new_sections = [Section(str(s["kind"]), int(s["start_bar"]), int(s["end_bar"])) for s in sections]
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                errors.append(f"złe sekcje: {error}")
            else:
                try:
                    check_sections(new_sections)
                    if _manual_path(self.analysis_dir, path).is_file():
                        raise ValueError("sekcje tego utworu właściciel ustawił sam: zostaw je (propozycja bez „sections”)")
                    ordered = sorted(new_sections, key=lambda x: x.start_bar)
                    if ordered[0].start_bar != 1:
                        raise ValueError("sekcje muszą zaczynać się od taktu 1")
                    whole = max((s["end_bar"] for s in show.track.get("sections", [])), default=0)
                    if ordered[-1].end_bar < whole:
                        raise ValueError(f"sekcje muszą sięgać do końca utworu: ostatnia kończy się na {ordered[-1].end_bar}, a utwór na {whole}")
                    for before, after in zip(ordered, ordered[1:]):
                        if before.end_bar != after.start_bar:
                            raise ValueError(f"dziura w sekcjach od taktu {before.end_bar} do {after.start_bar}: byłoby tam ciemno")
                except ValueError as error:
                    errors.append(str(error))
        added = []
        if items is not None:
            show.items = [i for i in show.items if not by_agent(i)]
        owner = [i for i in show.items if i.layer == "reczne" and not by_agent(i)]
        parts = [s.end_bar for s in new_sections or []] or [s["end_bar"] for s in show.track.get("sections", [])]
        last = max(parts, default=0)
        for raw in items or []:
            try:
                item = Item("reczne", str(raw["effect"]), float(raw["start_bar"]), float(raw["end_bar"]),
                            dict(raw.get("params") or {}))
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                errors.append(f"zły element ({error}): potrzebne effect, start_bar, end_bar i params")
                continue
            if item.effect not in AGENT_EFFECTS:
                errors.append(f"efekt „{item.effect}” niedostępny dla agenta, dostępne: {', '.join(AGENT_EFFECTS)}")
                continue
            if last and not 1 <= item.start_bar < item.end_bar <= last:
                errors.append(f"„{item.effect}” w taktach {item.start_bar:g}–{item.end_bar:g}: utwór ma takty od 1 do {last:g}")
                continue
            try:
                item.params = agent_words.params(item.effect, item.params) | {"lane": agent_words.LANES.get(item.effect, "Agent"), "by": "agent"}
            except ValueError as error:
                errors.append(f"{error} (bar {item.start_bar:g})")
                continue
            if item.effect == "hit" and item.end_bar - item.start_bar > HIT_BARS:
                errors.append(f"hit (bar {item.start_bar:g}): at most {HIT_BARS} bar; for longer light choose a brighter loop")
                continue
            if item.effect == "blackout" and item.end_bar - item.start_bar > agent_words.BLACKOUT_BARS:
                errors.append(f"blackout (bar {item.start_bar:g}): at most {agent_words.BLACKOUT_BARS} bars")
                continue
            under = next((o for o in owner if o.start_bar < item.end_bar and o.end_bar > item.start_bar), None)
            if under is not None:
                errors.append(f"„{item.effect}” w takcie {item.start_bar:g} leży na nagraniu właściciela "
                              f"(takty {under.start_bar:g}–{under.end_bar:g}): tam nic nie dokładaj")
                continue
            problem = self._dry_run(item)
            if problem:
                errors.append(problem)
                continue
            added.append(item)
        if len(items or []) > MOST_ITEMS:
            errors.insert(0, f"{len(items)} items: at most {MOST_ITEMS}; loops and styles carry the show, items are accents")
        if quick := self._flashing(added, show.grid.seconds_per_bar):
            errors.append(quick)
        if errors:
            return {"ok": False, "errors": errors}
        if contrast is not None:
            show.track["contrast"] = round(float(contrast), 2)
        if style is not None or new_sections is not None or style_blocks is not None:
            kept = [Section(s["kind"], s["start_bar"], s["end_bar"]) for s in show.track.get("sections", [])]
            try:
                show = remake(show, new_sections or kept, self.rig, self.bank, style, style_blocks)
            except (ValueError, KeyError, TypeError) as error:
                return {"ok": False, "errors": [str(error)]}
        for raw in loops or []:
            try:
                raw = self._loop_at(show, raw, place)
            except ValueError as error:
                return {"ok": False, "errors": [str(error)]}
            problem = self._swap_loop(show, raw)
            if problem:
                return {"ok": False, "errors": [problem]}
        show.items += added
        if any(i.params["lane"] == "Agent" for i in added):
            lanes = show.track.setdefault("lanes", [])
            if not any(l["name"] == "Agent" for l in lanes):
                lanes.append(dict(AGENT_LANE))
        try:
            problems = validate(show, self.rig)
        except (KeyError, TypeError, ValueError) as error:
            problems = [f"element nie pasuje do efektu: {error}"]
        if problems:
            return {"ok": False, "errors": problems}
        return self._put(path, show, note, base) | ({"placed": place.placed} if place.placed else {})

    @staticmethod
    def _loop_at(show: Show, raw, place: Placer):
        """A loop given by a time belongs to the automatic block that plays at that time."""
        if not isinstance(raw, dict):
            return raw
        asked, raw = raw.get("start_bar"), place.bars([raw], 1)[0]
        if is_time(asked) and raw.get("end_bar") is None:
            playing = [i.start_bar for i in show.items if i.layer == "auto" and i.effect == "autoloop" and i.start_bar <= raw["start_bar"] < i.end_bar]
            if playing:
                raw["start_bar"] = max(playing)
                place.note(asked, max(playing))
        return raw

    def _put(self, path: str, show: Show, note: str, base: str) -> dict:
        show.track["proposal"] = {"note": note, "created": datetime.now().isoformat(timespec="seconds"), "base": base}
        save_show(show, self._proposal(path))
        return {"ok": True, "errors": [], "proposal": show.track["proposal"]}

    def save_proposal(self, path: str, show: Show, note: str) -> dict:
        """A whole show made elsewhere (an import) as the proposal, under the same rules."""
        path = self._canon(path)
        problems = validate(show, self.rig)
        return {"ok": False, "errors": problems} if problems else self._put(path, show, note, self._fingerprint(path))

    def save_review_proposal(self, path: str, show: Show, review: dict, publish_lock=None) -> dict | None:
        """Publish a reviewed automatic show only into an empty slot. Never replace a draft from another writer."""
        path = self._canon(path)
        problems = validate(show, self.rig)
        if problems:
            raise ValueError(problems[0])
        info = {"note": "Kontrast i krótka pauza przed dropem · Przegląd playlisty",
                "created": datetime.now().isoformat(timespec="seconds"), "base": "generated", "review": review}
        show.track["proposal"] = info
        self.shows_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".przeglad-", dir=self.shows_dir) as folder:
            part = Path(folder) / "pokaz.json"
            save_show(show, part)
            version = hashlib.sha1(part.read_bytes()).hexdigest()[:12]
            target = self._proposal(path)
            with publish_lock if publish_lock is not None else nullcontext():
                if self._saved(path).exists():
                    return None
                try:
                    # Windows rename and POSIX hard-link both publish a whole file without replacing an existing one.
                    (os.rename if os.name == "nt" else os.link)(part, target)
                except FileExistsError:
                    return None
        return info | {"version": version}

    def _swap_loop(self, show: Show, raw: dict) -> str | None:
        """Put another autoloop into the automatic blocks that start at start_bar (or from it, before end_bar)."""
        from .generate import loops_by_name, shaped
        try:
            name, a = str(raw["loop"]), float(raw["start_bar"])
            b = float(raw["end_bar"]) if raw.get("end_bar") is not None else None
        except (KeyError, TypeError, ValueError) as error:
            return f"zły wpis w loops: {error!r}"
        bank = loops_by_name(self.bank)
        if name not in bank:
            return f"nie ma autoloopa „{name}”, dostępne: {', '.join(bank)}"
        blocks = [i for i in show.items if i.layer == "auto" and i.effect == "autoloop"
                  and (i.start_bar == a if b is None else a <= i.start_bar < b)]
        if not blocks:
            starts = sorted(i.start_bar for i in show.items if i.layer == "auto" and i.effect == "autoloop")
            return f"od taktu {a:g} nie zaczyna się żaden autoloop; zaczynają się od: {', '.join(f'{s:g}' for s in starts)}"
        for item in blocks:
            kind = next((s["kind"] for s in show.track["sections"] if s["start_bar"] <= item.start_bar < s["end_bar"]), "groove")
            item.params = item.params | {"loop": shaped(bank[name], kind, item.params["loop"]["heads"].get("cycle") if kind == "build" else None)}
        return None

    @staticmethod
    def _flashing(items: list[Item], spb: float) -> str | None:
        """Many quick hits are a strobe by another name: the same limits."""
        from .flicker import runs
        starts = sorted({i.start_bar for i in items if i.effect != "move"})
        gaps = list(zip(starts, starts[1:]))
        free = -1e9
        for a, b in runs(gaps, spb):
            begin, end = gaps[a][0], gaps[b - 1][1]
            if (end - begin) * spb > STROBE_MAX_SECONDS or begin < free:
                return f"the items from bar {begin:g} to {end:g} flash like a strobe: at most {STROBE_MAX_SECONDS:g} s, then {STROBE_MIN_GAP_BARS:g} bars without"
            free = end + STROBE_MIN_GAP_BARS
        return None

    # ---- your decision
    def _dry_run(self, item: Item) -> str | None:
        """Run the item's effect once on a blank frame: a proposal that cannot play is refused now."""
        only = item.params.get("only")
        if only is not None and (not isinstance(only, list) or not set(only) <= STATE_FIELDS):
            return f"„only” może zawierać tylko: {', '.join(sorted(STATE_FIELDS))}"
        frame = {key: FixtureState() for key in self.rig.fixtures}
        try:
            for bar in (item.start_bar, (item.start_bar + item.end_bar) / 2):
                EFFECTS[item.effect](Ctx(self.rig, frame, item.params, bar, item))
        except Exception as error:                    # any failure here would stop the lights later
            return f"element „{item.effect}” w takcie {item.start_bar:g} nie działa: {error!r}"
        return None

    def accept(self, path: str, version: str | None = None) -> None:
        """`version`: the proposal that was looked at (proposal()); a newer one is not taken in its place."""
        path = self._canon(path)
        found = self.review_proposal(path)
        if found is None:
            raise ValueError("nie ma propozycji dla tego utworu")
        show, proposal = found
        if proposal.get("base") != self._fingerprint(path):
            raise ValueError("Twój pokaz zmienił się po tej propozycji — odrzuć ją i poproś agenta o nową")
        if version is not None and version != proposal["version"]:
            raise ValueError("agent podmienił tę propozycję na nowszą: obejrzyj ją i przyjmij jeszcze raz")
        problems = validate(show, self.rig)
        if problems:                                   # written by an older version of the program, or by hand
            raise ValueError(f"ta propozycja łamie zasady ({problems[0]}): odrzuć ją i poproś agenta o nową")
        show.track.pop("proposal", None)
        if self._saved(path).is_file():
            shutil.copyfile(self._saved(path), self.shows_dir / f"{track_slug(path)}.bak.json")
        save_show(show, self._saved(path))
        (self.shows_dir / "przed" / f"{track_slug(path)}.json").unlink(missing_ok=True)   # accepting is a decision
        self._proposal(path).unlink()

    def reject(self, path: str) -> None:
        path = self._canon(path)
        if not self._proposal(path).is_file():
            raise ValueError("nie ma propozycji dla tego utworu")
        self._proposal(path).unlink()


def vocabulary(bank: dict | None = None, rig=None) -> dict:
    """What an agent may put in a proposal."""
    return agent_words.vocabulary(bank or {}, styles(), rig)
