"""The agent's way in: whole playlists from the command line, without clicking through the page.

    python -m lightshow.agent lists
    python -m lightshow.agent describe --list "Sobota" --only-warnings
    python -m lightshow.agent propose plan.json
    python -m lightshow.agent describe <id> --proposal

One JSON object a line. The agent writes proposals only; `accept` is for when the owner said yes. VirtualDJ's files
are only read. LIGHTSHOW_SHOWS and LIGHTSHOW_ANALYSIS point it at copies (tests, trials).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import unicodedata

from .agent_words import colour_name
from .analysis import _manual_path, load_sections, track_slug
from .audio import compute_energy, load_energy, per_bar, sections_from_bass
from .engine import render
from .hearing import SINGS, compute_heard, load_heard, mean, same_music, singing, sounds
from .minutes import clock
from .proposals import Library, by_agent, vocabulary
from .vdj_db import _norm, find
from .settings import DATA
from .vdj_library import databases, folder, list_names, load_library, read_list, show_status

KIND_PL = {"intro": "intro", "groove": "groove", "build": "build", "drop": "drop", "break": "przerwa", "outro": "outro"}
PHRASE = 4
STEP = 4 / 13                # bars between two looks at the light
SILENT = 5                   # loudness (0-100) below which nothing plays
JUMP = 0.35                  # a change of the bass between 4-bar phrases that ought to be the edge of a part
LONG_PART = 48
HALF_BPM = 75                # dance music on a slower grid than this is counted at half its tempo
LEAD_IN_S = 4.0              # seconds of music before bar 1 worth knowing: the light of the first part plays there


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower()).replace("ł", "l")
    return "".join(c for c in text if not unicodedata.combining(c))


def open_library() -> Library:
    """The user's tracks (the VirtualDJ databases of the settings, like the program), rig and autoloops."""
    from .autoloops import load_bank
    from .rig import Rig
    from .vdj_db import load_tracks
    rig = Rig.load()
    bank = load_bank(rig)
    tracks = {}
    for database in reversed(databases()):               # the first one named counts first
        tracks |= load_tracks(database)
    return Library(tracks, Path(os.environ.get("LIGHTSHOW_SHOWS", DATA / "shows" / "tracks")),
                   Path(os.environ.get("LIGHTSHOW_ANALYSIS", DATA / "analysis")), rig, bank)


class Agent:
    def __init__(self, lib: Library, docs: Path | None = None, rows: list[dict] | None = None, server=None):
        self.lib, self.docs = lib, Path(docs or folder() or DATA / "bez-virtualdj")
        self.rows = {_norm(r["path"]): r for r in rows or []}
        self.server = server                           # posts to the running program; None: work on the files
        self.by_id = {track_slug(t.path or key): t.path or key for key, t in lib.tracks.items()}

    # ---- which tracks
    def path(self, ref: str) -> str:
        """A track by its id or its path."""
        if ref in self.by_id:
            return self.by_id[ref]
        track = find(self.lib.tracks, ref)
        if track is None:
            raise ValueError(f"nie znam utworu „{ref}” (nie ma go w VirtualDJ albo nie ma siatki rytmu)")
        return track.path or ref

    def lists(self) -> list[dict]:
        out = []
        for name in list_names(self.docs / "Playlists"):
            paths = read_list(self.docs / "Playlists", name)
            paths = list(dict.fromkeys(paths))               # a list may hold a track twice
            ready = sum(find(self.lib.tracks, p) is not None for p in paths)
            out.append({"list": name, "tracks": len(paths), "ready": ready, "without_grid": len(paths) - ready})
        return out

    def find(self, playlist: str | None = None, query: str = "") -> dict:
        missing, words = [], _plain(query).split()
        if playlist is not None:
            paths = []
            for p in dict.fromkeys(read_list(self.docs / "Playlists", playlist)):
                track = find(self.lib.tracks, p)
                paths.append(track.path or p) if track is not None else missing.append(p)
        else:
            paths = list(self.by_id.values())
        return {"tracks": [self._brief(p) for p in paths if all(w in _plain(p) for w in words)], "without_grid": missing}

    def _brief(self, path: str) -> dict:
        row = self.rows.get(_norm(path), {})
        last = row.get("last_play")
        return {"id": track_slug(path), "name": Path(path.replace("\\", "/")).stem, "path": path,
                "bpm": round(find(self.lib.tracks, path).grid.bpm, 1), "genre": row.get("genre"),
                "plays": row.get("play_count") or 0, "last_played": time.strftime("%Y-%m-%d", time.localtime(last)) if last else None,
                "status": show_status(path, self.lib.shows_dir, True), "proposal": self.lib.proposal(path) is not None}

    # ---- what a show looks like, in numbers
    def describe(self, ref: str, proposal: bool = False, bars: bool = False) -> dict:
        path = self.path(ref)
        track = find(self.lib.tracks, path)
        show = self.lib.proposal_show(path) if proposal else self.lib.current_show(path)
        if show is None:
            raise ValueError("nie ma propozycji dla tego utworu")
        energy = load_energy(self.lib.analysis_dir, track)
        low, rms = (per_bar(energy, "low"), per_bar(energy, "rms")) if energy else (None, None)
        if self._owner_parts(path):
            source = "manual"
        elif self.lib._saved(path).is_file() or proposal:
            source = "saved" if not proposal else "proposal"
        else:
            source = next((s.source for s in load_sections(self.lib.analysis_dir, path, track, energy)), "pattern")
        sections = [self._part(show, s, low, rms) for s in show.track.get("sections", [])]
        heard = load_heard(self.lib.analysis_dir, track)
        if heard:
            self._listened(sections, heard)
        yours = [i for i in show.items if i.layer == "reczne" and not by_agent(i)]
        out = self._brief(path)
        del out["path"]
        if show.track.get("style_blocks"):
            out["style_blocks"] = show.track["style_blocks"]
        out |= {"style": show.track.get("style"), "sections_from": source, "sections": sections,
                "owner_blocks": sorted({(i.start_bar, i.end_bar) for i in yours}),
                "agent_items": [{"effect": i.effect, "start_bar": i.start_bar, "end_bar": i.end_bar} for i in show.items if by_agent(i)],
                "warnings": self._warnings(sections, source, low, rms)}
        out["minutes"] = {"bar_1_at_s": round(show.grid.first_beat, 2), "seconds_per_bar": round(show.grid.seconds_per_bar, 3)}
        out["length"] = clock(track.length_s) if track.length_s else None
        if track.grid.first_beat > LEAD_IN_S:
            out["lead_in_s"] = round(track.grid.first_beat)
            out["lead_in_note"] = (f"{round(track.grid.first_beat)} s of music play before the first counted bar; the light of the first section covers them "
                                   "and nothing can be placed there. If they are an important part of the track, tell the owner: only they can move the grid in VirtualDJ")
        if source == "manual" and out["warnings"]:
            out["sections_note"] = ("these are their own sections, you cannot change them; where they disagree with the sound (see warnings, parts_from_bass, singing) "
                                    "work with loops and items, and say in your answer which bars you would move")
        if track.grid.bpm < HALF_BPM:
            out["bpm_note"] = (f"the beat grid probably counts at half the tempo: one bar here lasts {240 / track.grid.bpm:.1f} s, two ordinary bars. "
                               "So 8 bars here are a usual 16-bar part; the bar numbers are right as they are")
        key = self.rows.get(_norm(path), {}).get("key")
        if key:
            out["key"] = f"{key} ({'minor' if str(key).endswith('m') else 'major'})"
        out["singing"] = singing(heard["vocals"]) if heard else None
        if heard:
            tune = heard["melody"]
            out["melody_per_4_bars"] = [round(100 * mean(tune, k, min(k + PHRASE, len(tune) + 1))) for k in range(1, len(tune) + 1, PHRASE)]
        if low:
            heard = sections_from_bass(low)
            out["parts_from_bass"] = heard and [[s.kind, s.start_bar, s.end_bar] for s in heard]
            if bars:
                out["bass_per_bar"] = [round(100 * v) for v in low]
            step = range(0, len(low), PHRASE)
            out["bass_per_4_bars"] = [round(100 * sum(low[k:k + PHRASE]) / len(low[k:k + PHRASE])) for k in step]
            out["loudness_per_4_bars"] = [round(100 * sum(rms[k:k + PHRASE]) / len(rms[k:k + PHRASE])) for k in step]
        return out

    def _part(self, show, section: dict, low, rms=None) -> dict:
        """One part: its autoloops, its average brightness (0-100) and the music's bass there."""
        a, b = section["start_bar"], section["end_bar"]
        loops = [{"start_bar": i.start_bar, "loop": i.params["loop"]["name"]} for i in show.items
                 if i.layer == "auto" and i.effect == "autoloop" and a <= i.start_bar < b]
        fixtures = self.lib.rig.fixtures
        sums, count, bar = {"pars": 0.0, "heads": 0.0, "cob": 0.0}, 0, a + STEP / 2
        seen: dict[str, float] = {}
        kinds = {"pars": ("par", "par_uv"), "heads": ("head",), "cob": ("cob",)}
        groups = {name: [k for k, f in fixtures.items() if f.kind in kind] for name, kind in kinds.items()}
        while bar < b:
            frame = render(show, self.lib.rig, show.grid.seconds_at(bar))
            for name, keys in groups.items():
                sums[name] += sum(frame[k].intensity for k in keys) / max(1, len(keys))
            for key in (*groups["pars"], *groups["heads"]):
                if frame[key].intensity > 0.05:
                    name = colour_name(frame[key].color)
                    seen[name] = seen.get(name, 0.0) + frame[key].intensity
            count, bar = count + 1, bar + STEP           # steps off the beat, so pulsing patterns average out
        out = {"kind": section["kind"], "start_bar": a, "end_bar": b, "time": f"{clock(show.grid.seconds_at(a))}-{clock(show.grid.seconds_at(b))}",
               "loops": [l["loop"] for l in loops],
               "loop_starts": [l["start_bar"] for l in loops]} | {k: round(100 * v / max(1, count)) for k, v in sums.items()}
        out["brightness"] = round(sum(len(keys) * out[name] for name, keys in groups.items()) / max(1, sum(map(len, groups.values()))))
        total = sum(seen.values())
        out["colours"] = [name for name, w in sorted(seen.items(), key=lambda x: -x[1]) if w > 0.1 * total]
        if rms and rms[a - 1:b - 1]:
            out["loudness"] = round(100 * sum(rms[a - 1:b - 1]) / len(rms[a - 1:b - 1]))
        if any(i.effect == "strobe" and a <= i.start_bar < b for i in show.items):
            out["strobe"] = True
        if low and low[a - 1:b - 1]:
            out["bass"] = round(100 * sum(low[a - 1:b - 1]) / len(low[a - 1:b - 1]))
        return out

    @staticmethod
    def _listened(sections: list[dict], heard: dict) -> None:
        """What each part sounds like, in words, and which earlier part plays the same music."""
        spans = [(int(s["start_bar"]), int(s["end_bar"])) for s in sections]
        for part, (a, b), same in zip(sections, spans, same_music(heard, spans)):
            bars = heard["vocals"][a - 1:b - 1]
            if not bars:
                continue
            part["sounds"] = sounds(heard, a, b, part["bass"] / 100 if "bass" in part else None)
            part["singing"] = round(100 * sum(v >= SINGS for v in bars) / len(bars))
            part["melody"] = round(100 * mean(heard["melody"], a, b))
            if same is not None:
                part["same_music_as"] = spans[same][0]

    def _owner_parts(self, path: str) -> bool:
        return _manual_path(self.lib.analysis_dir, path).is_file()

    @staticmethod
    def _warnings(sections: list[dict], source: str, low, rms=None) -> list[str]:
        out = []
        if low is None:
            out.append("dźwięk jeszcze nie przeczytany: uruchom `audio`, inaczej sekcje są tylko z markerów albo zgadnięte")
        if source == "pattern":
            out.append("sekcje zgadnięte: ani markerów VirtualDJ, ani przerwy słyszalnej w dźwięku")
        loud = max((s.get("bass", 0) for s in sections), default=0)
        for s in sections:
            where = f"{KIND_PL[s['kind']]} {s['start_bar']}–{s['end_bar'] - 1}"
            if s["kind"] == "drop" and s.get("loudness", 100) < SILENT:
                out.append(f"{where}: drop w ciszy, tam nic nie gra")
            elif loud and s["kind"] == "drop" and s.get("bass", loud) < 0.6 * loud:
                out.append(f"{where}: mało basu ({s['bass']} przy {loud} w najmocniejszej części)")
            if loud and s["kind"] == "break" and s.get("bass", 0) > 0.7 * loud:
                out.append(f"{where}: pełny bas ({s['bass']} przy {loud}), to może nie być przerwa")
            if s["end_bar"] - s["start_bar"] > LONG_PART:
                out.append(f"{where}: bardzo długa część")
        drops, breaks = [s for s in sections if s["kind"] == "drop"], [s for s in sections if s["kind"] == "break"]
        if drops and breaks and all("pars" in s for s in drops + breaks) \
                and min(d["pars"] + d["heads"] for d in drops) <= max(b["pars"] + b["heads"] for b in breaks):
            out.append("któryś drop nie jest jaśniejszy od przerwy")
        if low:
            edges = [e for s in sections for e in (s["start_bar"], s["end_bar"])]
            means = [sum(low[k:k + PHRASE]) / len(low[k:k + PHRASE]) for k in range(0, len(low), PHRASE)]
            for k in range(1, len(means) - 1):
                bar, change = 1 + k * PHRASE, means[k] - means[k - 1]
                before, after = means[max(0, k - 2):k], means[k:k + 2]
                stays = abs(sum(after) / len(after) - sum(before) / len(before)) >= JUMP    # not just a short stop
                if abs(change) >= JUMP and stays and all(abs(e - bar) >= PHRASE for e in edges):
                    out.append(f"bas {'wchodzi' if change > 0 else 'znika'} w takcie {bar}, a sekcja się tam nie zmienia")
        if rms:
            sound = next((n for n in range(len(rms), 0, -1) if rms[n - 1] > 0.05), 0)
            if len(rms) - sound > 8:
                out.append(f"cisza od taktu {sound + 1} do końca pliku: tam powinno być tylko outro")
        return out

    # ---- proposals
    def _heard(self, path: str) -> tuple:
        """(parts from the bass or None, bass per bar, loudness per bar)"""
        energy = load_energy(self.lib.analysis_dir, find(self.lib.tracks, path))
        if not energy:
            return None, None, None
        low = per_bar(energy, "low")
        return sections_from_bass(low), low, per_bar(energy, "rms")

    def propose(self, plans: list[dict], check: bool = False) -> list[dict]:
        if not isinstance(plans, list):
            raise ValueError("plan to lista utworów: [{\"track\": id, \"note\": …}, …]")
        out = []
        for plan in plans:
            ref = str(plan.get("track", "")) if isinstance(plan, dict) else ""
            try:
                unknown = set(plan) - {"track", "note", "style", "sections", "loops", "items", "contrast", "style_blocks"}
                if unknown:
                    raise ValueError(f"nieznane pola planu: {', '.join(sorted(unknown))}")
                if not str(plan.get("note", "")).strip():
                    raise ValueError("brak „note”: jednego zdania dla właściciela, co i dlaczego")
                path = self.path(ref)
                done = self.lib.propose(path, str(plan["note"]), plan.get("style"), self._sections(path, plan.get("sections")),
                                        plan.get("items"), plan.get("loops"), plan.get("contrast"), plan.get("style_blocks"))
                out.append({"track": ref, "ok": done["ok"], "errors": done["errors"]} | ({"placed": done["placed"]} if "placed" in done else {}))
                if check and done["ok"]:
                    from .mcp_server import measured
                    out[-1]["check"] = measured(self, path)
            except (ValueError, TypeError, AttributeError) as error:
                out.append({"track": ref, "ok": False, "errors": [str(error)]})
        return out

    def _sections(self, path: str, given) -> list[dict] | None:
        if given is None:
            return None
        if self._owner_parts(path):
            raise ValueError("sekcje tego utworu właściciel ustawił sam: zostaw je (plan bez „sections”)")
        if given != "bass":
            return [dict(zip(("kind", "start_bar", "end_bar"), s)) if isinstance(s, list) else s for s in given]
        heard = self._heard(path)[0]
        if heard is None:
            raise ValueError("w basie nie słychać przerw i powrotów: podaj sekcje sam albo zostaw obecne")
        return [{"kind": s.kind, "start_bar": s.start_bar, "end_bar": s.end_bar} for s in heard]

    def draft(self, refs: list[str], style: str | None = None) -> tuple[list[dict], list[dict]]:
        """A plan for many tracks to start from: (plans, one line about each track with what to look at).
        Tracks the owner recorded on are skipped; parts come from the bass where it disagrees with the present ones."""
        plans, look = [], []
        for ref in refs:
            d = self.describe(ref)
            line = {k: d[k] for k in ("id", "name", "bpm", "genre", "status")}
            look.append(line)
            if d["owner_blocks"]:
                line["skipped"] = "właściciel ma tu swoje nagranie"
                continue
            if "lead_in_s" in d:
                line["lead_in_s"] = d["lead_in_s"]
            plan, (heard, low, rms) = {"track": d["id"], "note": ""}, self._heard(self.path(ref))
            if d["sections_from"] == "manual":
                heard = None
            now = [(s["kind"], s["start_bar"]) for s in d["sections"] if s["kind"] == "drop"]
            if style:
                plan["style"] = style
            if heard and [(s.kind, s.start_bar) for s in heard if s.kind == "drop"] != now:
                plan["sections"] = "bass"
                drops = [str(s.start_bar) for s in heard if s.kind == "drop"]
                plan["note"] = f"drop tam, gdzie wraca bas: takt {', '.join(drops)}"
                line["drops"] = drops
                line["drops_before"] = [str(bar) for _, bar in now]
            else:
                line["drops"] = [str(bar) for _, bar in now]
            if style and style != d["style"]:
                plan["note"] = "; ".join(filter(None, [plan["note"], f"styl {style}"]))
            line["look_at"] = d["warnings"]
            if "sections" in plan:                       # what is still odd about the parts the plan would bring
                new = [{"kind": s.kind, "start_bar": s.start_bar, "end_bar": s.end_bar,
                        "bass": round(100 * sum(low[s.start_bar - 1:s.end_bar - 1]) / (s.end_bar - s.start_bar))} for s in heard]
                line["look_at"] = self._warnings(new, "bass", low, rms)
            elif low and not heard and d["sections_from"] != "manual":
                line["look_at"].append("w basie nie słychać przerw: sekcje zostały takie, jak były, sprawdź je")
            if heard and any(s.kind == "drop" and s.end_bar - s.start_bar < 8 for s in heard):
                line["look_at"].append("któryś drop jest krótszy niż 8 taktów")
            if plan["note"]:
                plans.append(plan)
        return plans, look

    def match(self, ref: str, film: dict) -> dict:
        """Which minute of a film is which minute of the file (film.py), and every part with both its times."""
        from .film import match
        path = self.path(ref)
        track = find(self.lib.tracks, path)
        energy = load_energy(self.lib.analysis_dir, track)
        if not energy:
            raise ValueError("dźwięk pliku jeszcze nie przeczytany: uruchom najpierw `audio`")
        got = match(energy, track.grid, film)
        end = film["from"] + film["step"] * len(film["bass"])
        parts = []
        for s in (self.lib.proposal_show(path) or self.lib.current_show(path)).track.get("sections", []):
            at = track.grid.seconds_at(s["start_bar"])
            there = (at - got["start"]) / got["tempo"]
            parts.append({"kind": s["kind"], "start_bar": s["start_bar"], "time": clock(at),
                          "film": clock(there) if film["from"] <= there < end else None})
        return got | {"rule": "file seconds = start + tempo * film seconds", "sections": parts}

    def pending(self, refs: list[str] | None = None) -> list[dict]:
        paths = [self.path(r) for r in refs] if refs is not None else list(self.by_id.values())
        found = [(p, self.lib.proposal(p)) for p in paths]
        return [{"id": track_slug(p), "name": Path(p.replace("\\", "/")).stem, "note": info.get("note"), "created": info.get("created")}
                for p, info in found if info]

    def _decide(self, action: str, refs: list[str]) -> list[dict]:
        out = []
        for ref in refs:
            try:
                path = self.path(ref)
                if self.server is not None:            # the program has the track in memory: it must do it itself
                    seen = (self.lib.proposal(path) or {}).get("version")
                    done = self.server(f"proposal/{action}", {"path": path} | ({"version": seen} if seen else {}))
                    out.append({"track": ref, "ok": bool(done.get("ok")), "errors": [done["error"]] if done.get("error") else []})
                else:
                    getattr(self.lib, action)(path)
                    out.append({"track": ref, "ok": True, "errors": []})
            except ValueError as error:
                out.append({"track": ref, "ok": False, "errors": [str(error)]})
        return out

    def accept(self, refs: list[str]) -> list[dict]:
        return self._decide("accept", refs)

    def reject(self, refs: list[str]) -> list[dict]:
        return self._decide("reject", refs)

    def audio(self, refs: list[str]):
        """Read the sound of these tracks (about five seconds each, kept for later)."""
        for ref in refs:
            track = find(self.lib.tracks, self.path(ref))
            ok = compute_energy(self.lib.analysis_dir, track) is not None
            compute_heard(self.lib.analysis_dir, track)
            yield {"track": ref, "ok": ok} | ({} if ok else {"errors": ["nie da się przeczytać pliku (brak dysku albo format)"]})


def _running():
    """The way to the running program, or None when it is off (or the files are copies)."""
    from .mcp_server import LIVE_URL, _live
    import urllib.request
    if ("LIGHTSHOW_SHOWS" in os.environ or "LIGHTSHOW_ANALYSIS" in os.environ) and "LIGHTSHOW_URL" not in os.environ:
        return None
    try:
        urllib.request.urlopen(f"{LIVE_URL}/live/rig.json", timeout=1).read()
        return _live
    except OSError:
        return None


def main(argv: list[str] | None = None, agent: Agent | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lightshow.agent", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("lists", help="VirtualDJ playlists: how many tracks, how many ready")
    sub.add_parser("vocabulary", help="styles, autoloops, effects and limits a plan may use")
    for name, text in (("tracks", "tracks of a playlist or a search"), ("audio", "read the sound (needed once per track)"),
                       ("draft", "a plan file to start from: parts from the bass, one style for all"),
                       ("describe", "parts, autoloops, brightness, bass and warnings"), ("pending", "proposals waiting for the owner"),
                       ("accept", "ONLY when the owner said yes: proposals become shows"), ("reject", "throw proposals away")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("track", nargs="*", help="ids or paths")
        cmd.add_argument("--list", help="a whole VirtualDJ playlist")
        cmd.add_argument("--query", help="words of the name")
        if name == "draft":
            cmd.add_argument("--style", help="bigroom, techno, disco or mój (the owner's own patterns); without it each track keeps its style")
            cmd.add_argument("-o", "--out", required=True, help="where to write the plan")
        if name == "describe":
            cmd.add_argument("--proposal", action="store_true", help="the waiting proposal instead of the current show")
            cmd.add_argument("--bars", action="store_true", help="the bass bar by bar too")
            cmd.add_argument("--only-warnings", action="store_true", help="only tracks with something to look at, short")
    cmd = sub.add_parser("propose", help="a JSON file with a list of plans")
    cmd.add_argument("file")
    cmd.add_argument("--check", action="store_true", help="measure each proposal: brightness every 4 bars, drops, repeated loops, warnings")
    cmd = sub.add_parser("match", help="which minute of a film is which minute of the file")
    cmd.add_argument("track", help="id or path")
    cmd.add_argument("--film", required=True, help="a file with what film.heard() gave (tools/film/film.js)")
    args = parser.parse_args(argv)
    if agent is None:
        agent = Agent(open_library(), rows=load_library(databases()), server=_running())

    failed = False

    def say(data) -> None:
        nonlocal failed
        failed = failed or (isinstance(data, dict) and data.get("ok") is False)
        print(json.dumps(data, ensure_ascii=False), flush=True)

    try:
        if args.command in ("lists", "vocabulary"):
            data = agent.lists() if args.command == "lists" else vocabulary(agent.lib.bank, agent.lib.rig)
            for row in data if isinstance(data, list) else [data]:
                say(row)
            return 0
        if args.command == "propose":
            for row in agent.propose(json.loads(Path(args.file).read_text(encoding="utf-8-sig")), args.check):
                say(row)
            return int(failed)
        if args.command == "match":
            from .film import read_film
            say(agent.match(args.track, read_film(args.film)))
            return int(failed)
        refs = list(args.track)
        if args.list or args.query:
            found = agent.find(args.list, args.query or "")
            refs += [t["id"] for t in found["tracks"]]
            if found["without_grid"]:
                print(f"bez siatki rytmu ({len(found['without_grid'])}): trzeba je przeanalizować w VirtualDJ", file=sys.stderr)
        elif not refs and args.command != "pending":
            parser.error("podaj utwory, --list albo --query")
        if args.command == "tracks":
            rows = [agent._brief(agent.path(r)) for r in refs]
        elif args.command == "draft":
            plans, rows = agent.draft(refs, args.style)
            Path(args.out).write_text(json.dumps(plans, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"plan dla {len(plans)} utworów: {args.out}", file=sys.stderr)
        elif args.command == "pending":
            rows = agent.pending(refs if args.track or args.list or args.query else None)
        elif args.command == "describe":
            rows = _describe_all(agent, refs, args)
        elif args.command in ("accept", "reject"):
            if args.list or args.query:
                refs = [p["id"] for p in agent.pending(refs)]
            rows = agent.accept(refs) if args.command == "accept" else agent.reject(refs)
        else:
            rows = agent.audio(refs)
        for row in rows:
            say(row)
    except (ValueError, OSError) as error:
        say({"ok": False, "errors": [str(error)]})
    return int(failed)


def _describe_all(agent: Agent, refs: list[str], args):
    for ref in refs:
        try:
            data = agent.describe(ref, args.proposal, args.bars)
        except ValueError as error:
            if args.proposal and (args.list or args.query):
                continue                               # a playlist: only the tracks that have a proposal
            yield {"track": ref, "ok": False, "errors": [str(error)]}
            continue
        if not args.only_warnings:
            yield data
        elif data["warnings"]:
            yield {k: data[k] for k in ("id", "name", "bpm", "genre", "status", "style", "sections_from", "warnings")}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
