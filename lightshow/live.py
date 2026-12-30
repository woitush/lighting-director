"""Live mode: the show computed while it plays, plus the operator panel.

    python -m lightshow.live [--show PATH] [--lan] [--lamps] [--port 8765]

The simulator page (live.html) plays the track and reports its position; the
server renders show + operator 40 times a second and streams the frames back
(and to the lamps with --lamps). The panel (panel.html) is reachable from the
home network with --lan and needs the 4-digit code printed at start.
"""

from __future__ import annotations

import argparse
import base64
import copy
from functools import partial
from http.server import ThreadingHTTPServer
import ipaddress
import json
import math
import os
from pathlib import Path
import queue
import secrets
import socket
import stat
import threading
import time
from urllib.parse import parse_qs, urlsplit

from .effects import EFFECTS, Ctx, FixtureState
from .audience import info as audience_info
from .crossfade import Pour, pour_home, pour_once
from .engine import STROBE_ON_FRACTION, render, to_dmx
from .autoloops import BANKS as AUTOLOOP_BANKS, Player, render_autoloop
from .looks import Deck, load_bank
from .moves import check as check_move
from .optics import SIM_GOBOS, darken, laser_only
from .grid import Grid
from .export import OUT, rig_json, show_meta
from .operator import HEAD_TARGETS, Operator, apply_hands, apply_toggles
from .palettes import PALETTES
from .rig import Rig
from .safety import guard, risky
from .serve import SIM, Handler
from .settings import HOME, KEYS, OUTPUT, ROOM, VIRTUALDJ
from .show import STROBE_MIN_GAP_BARS, load_show, made_safe, validate
from .vdj_follow import same_track as _same_track

FPS = 40
BODY_MAX, EDITOR_BODY_MAX = 4096, 2 << 20      # bytes of one command; a slider recorded through a whole track is long
LEAD_MAX_MS, HOME_LEAD_MS = 500, 100      # Hexa and Glide answer after about 0.12 s, Hue a little sooner
TOKEN_COOKIE = "lstoken"
MAX_FAILED_LOGINS = 5
LOCKOUT_S = 30.0
LOCAL = ("127.0.0.1", "::1")
DESK_STALE_S = 3.0          # the editor's player lets go of the lights this long after its last report
DESK_IDLE_S = 20.0          # a paused editor player holds the lights this long after your last move in it
DESK_JUMP_S = 0.75          # a report this far from where the player should be is a jump, not drift
AUDITION_STALE_S = 10.0     # keys shown on the stage (not recorded) are forgotten this long after the player went quiet
TAP_PREVIEW_S = 0.05        # a safe hit should be visible even when both input edges arrive between output frames
AUDIO_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".wav": "audio/wav",
               ".flac": "audio/flac", ".aif": "audio/aiff", ".aiff": "audio/aiff", ".ogg": "audio/ogg"}
EDITOR_DEMO = OUT / "demo.wav"          # your own short track for the demo; without it the demo is silent


class Transport:
    """Track position: anchored when the player reports it, extrapolated in between.

    The player reports at least once a second while playing; if it goes quiet
    (page closed), the position stops STALE_S after the last report.
    """

    STALE_S = 3.0

    def __init__(self):
        self.anchor_s, self.anchor_t, self.playing = 0.0, 0.0, False

    def set(self, seconds: float, playing: bool, now: float) -> None:
        self.anchor_s, self.anchor_t, self.playing = float(seconds), now, bool(playing)

    def position(self, now: float) -> float:
        if not self.playing:
            return self.anchor_s
        return self.anchor_s + min(max(0.0, now - self.anchor_t), self.STALE_S)

    def lost(self, now: float) -> bool:
        """It was playing and nobody has reported for STALE_S."""
        return self.playing and now - self.anchor_t > self.STALE_S

    def running_on(self, now: float) -> float:
        """Where the music is if it simply went on playing."""
        return self.anchor_s + (max(0.0, now - self.anchor_t) if self.playing else 0.0)


SIGNAL_LOST_S = 1.0     # VirtualDJ reports ~60 times a second: a second of silence means the MIDI is gone


class Live:
    def __init__(self, show, rig: Rig, cal: dict, code: str | None = None, clock=time.monotonic,
                 bank: dict | None = None, autoloops: dict | None = None, grids: dict | None = None):
        self.show, self.rig, self.cal, self.clock = show, rig, cal, clock
        self.grids = grids or {}         # beat grids of VirtualDJ tracks (vdj_db.load_grids)
        self.free_path: str | None = None  # last non-show track that started the autoloops
        self.found: dict[str, object] = {}  # track path -> its grid (or None), looked up once
        self.tracks: dict = {}           # VirtualDJ tracks with breaks (vdj_db.load_tracks)
        self.library_dbs: list[Path] = []               # VirtualDJ databases shown in the editor's library
        self.vdj_docs: Path | None = None               # Documents\VirtualDJ (Playlists, History)
        self._library: list[dict] | None = None
        self._library_at = -1e9
        self.music = None                                 # tracks from plain folders (own_music.OwnMusic)
        self.from_vdj: dict = {}
        self._music_revision, self._library_music_revision = 0, -1
        self.library_lock = threading.Lock()      # the library is read outside self.lock (it is slow)
        self.dbs_away: list[Path] = []            # databases that are not there now (their disk is not connected)
        self._dbs_read: dict[Path, tuple] = {}    # database -> (its date and size when read, its tracks)
        self._dbs_lock = threading.Lock()
        from .mixer import DEFAULT as MIX_DEFAULT
        self.mix = dict(MIX_DEFAULT)              # the Występ page's live mixer (never in a show)
        self.rhythm_mode, self.after_stop = "auto", "hold"
        self.strobe_timing = "music"
        self._strobe_pulse = False
        self._beat_gain = {1: 1.0, 2: 1.0}
        self._beat_gain_at = None
        from .vdj_filter import FilterResponse
        self._filter_response = FilterResponse()
        self.filter_fallback = False
        self._deck_accents = {}
        self._accent_gains = {}
        self._stop_at = None
        self._last_runtime_playing = False
        self._visual_colors = []
        self._visual_hit = 0.0
        self._visual_only = False
        self._visual_dark = False
        self._visual_source = None
        self._visual_source_id = 0
        self._preview_window = None
        self._visual_controls = None
        self._audience_wave = None
        from .mixer import MotionClock
        self.motion_show = MotionClock(step_max=0.5)        # the movement rate over a show (seconds)
        self.motion_loops = MotionClock(step_max=0.5)       # ... over the autoloops (bars)
        self.wave_lock = threading.Lock()         # one sound picture read at a time, outside self.lock
        self.shows_dir = OUT / "shows" / "tracks"     # your saved shows, one per track
        self.analysis_dir = OUT / "analysis"          # your corrected sections, one per track
        self.style: str | None = None                 # of tracks without a saved show; None: "mój", else "bigroom"
        self.track_shows: dict[str, object] = {}      # track path -> Show (or None), made once
        self.proposal_preview: str | None = None      # track whose agent proposal plays instead of your show
        from .playlist_review import PlaylistReview
        self.playlist_review = PlaylistReview()
        self.review_frame_lock = threading.Lock()   # simulator playback has its own cache and never holds the lighting lock
        self.review_frame_cache = None
        self.track_errors: dict[str, str] = {}        # track path -> why its show could not be used
        self.pour = Pour()                            # the other deck's show while you mix (crossfade.py)
        self._making: set[str] = set()                # tracks whose shows are being made in the background
        self._forgot = 0                              # counts forget_track: a show made meanwhile is out of date
        self._strobed: tuple[str, float] | None = None      # (track, when) of the last strobe a show gave
        self.loops_by_itself = False                  # the autoloops run for want of a show, not on your word
        self._silent = False                          # VirtualDJ went silent in the middle of a track
        self._rescue = False                          # ... and the autoloops play because of that alone
        self.lamp_line = None                         # the stage lamps' line (stage_line.py); None: simulator only
        self.audio_jobs: dict[str, threading.Thread] = {}   # track path -> reading its audio in the background
        self.analysis_progress: dict[str, dict] = {}
        self.wave_progress: dict[str, dict] = {}
        self.melody_jobs: dict[str, tuple[str, dict]] = {}
        from .home import HomeLights
        self.home = HomeLights.make(HOME["lights"], rig)   # Hue and Govee: the background, simulator only
        from .home_show import HomeShow
        self.home_show = HomeShow(self.home.lamps, rig)   # their own part of a show, besides following the stage
        self._home_told = None
        self.ha = None                                # the strips through Home Assistant (--ha)
        self.home_out = None                          # Hue, Hexa and Glide (--home)
        self._ha_told = ""
        self.lead = {"stage": 0, "home": HOME_LEAD_MS}      # ms the light runs ahead of the music (set_lead)
        self.settings_path: Path | None = None
        from .warden import Warden
        self.warden, self._bar_s = Warden(), 2.0      # what may stay lit, whatever adds up; the tempo it goes by
        self.smoke = None                             # mirror.Smoke with real lamps: the haze in the preview is the real one
        self.head_ways: dict[str, tuple[int, int]] = {}      # where the heads point: simulator, real lamps
        self.lamp_ways: dict[str, tuple[int, int]] = {}
        self.sim_cal = copy.deepcopy(cal)
        self.sim_cal["head"]["gobos"] = dict(SIM_GOBOS)
        self.sim_cal.setdefault("fog", {"channel": 1, "on": 255})["verified"] = True
        # A laser without an approved setting still shows in the simulator (as a plain beam); the lamps' own
        # calibration (self.cal) never gets this entry, so the real one stays dark.
        self.sim_cal["lasers"]["simulator"] = True
        approved = self.sim_cal["lasers"]["approved"]
        approved += [{"laser": key, "channels": {"1": 255}} for key, f in rig.fixtures.items()
                     if f.kind == "laser" and all(e.get("laser") != key for e in approved)]
        self.transport = Transport()
        # The editor's own player (edytor.html plays the track and reports where it is): while it reports,
        # it drives the lights and recording, unless VirtualDJ plays on air (that always wins).
        self.desk_path: str | None = None
        self.desk = Transport()
        self.desk_seen = -1e9
        self.desk_touched = -1e9                # your last move in Edycja (a paused player idles out after it)
        self.audition: dict[str, tuple] = {}     # slot -> (item, pressed at, longest hold s or None): keys shown, not recorded
        self.source = "player"          # "player": live.html plays the track; "vdj": VirtualDJ does
        self.follower = None            # set by vdj_follow.connect
        self.preview: dict | None = None  # head move shown instead of the show (pozycje.html)
        self.preview_t0 = 0.0
        self.backdrop = False           # plain light under the looks while nothing plays (looki.html)
        self.clock_t0 = clock()
        empty = {b: [None] * 32 for b in ("1", "2", "3", "4")}
        self.looks = Deck(bank if bank is not None else empty, show.grid.seconds_per_bar)
        self.autoloops = Player(autoloops or {b: [None] * 8 for b in AUTOLOOP_BANKS})
        lasers = [key for key, f in rig.fixtures.items() if f.kind == "laser"]
        off = [name for name in ("strobe", "fog") if not rig.allow[name]] + ([] if rig.allow["lasers"] else lasers)
        self.op = Operator(show.grid.seconds_per_bar, lasers, off)
        self.quiet = None               # pult.Quiet: dark until the next drop
        from .pult import buttons, first_pads
        self.buttons = buttons(self.op.lasers)
        self.pads = first_pads(self.op.lasers)        # what each pad of the controller does (9-16: with SHIFT)
        self.pads_down: frozenset[int] = frozenset()      # replaced, never changed: two threads read it
        self._pad_said: tuple[str, float] | None = None       # why a pad did nothing
        self._was_playing = False
        self.lock = threading.Lock()
        self.code = code or f"{secrets.randbelow(10000):04d}"
        self.tokens: set[str] = set()
        self.failed: dict[str, list[float]] = {}
        self.locked_until: dict[str, float] = {}
        self.local_addresses = LOCAL
        self.subscribers: dict[queue.Queue, bool] = {}     # queue -> wants status only
        self.running = False
        self.error: str | None = None
        self.thread: threading.Thread | None = None

    # ---- the editor's player ----
    def set_desk(self, path: str | None, seconds: float = 0.0, playing: bool = False, now: float = 0.0,
                 touch: bool = False) -> None:
        """A report from the editor's player; path None lets go of the lights at once. touch: you did something
        in Edycja (play, pause, a jump, a click on the ruler); a paused player holds the lights DESK_IDLE_S after it."""
        with self.lock:
            if path is None:
                self._drop_audition(now)
                if self.desk_path is not None and not self.vdj_on_air():      # the window closed or hidden while recording
                    self._end_open_blocks(self.desk_path, self.desk.position(now))
                self.desk_path, self.desk_seen = None, -1e9
                return
            path = self.canonical(path)
            if self.desk_path is not None:
                # Recording while the player jumps (⏪, ⏮, a click on the ruler) or changes the track: what was open
                # ends where the music was, never at the new place (that would cut it to nothing or stretch it).
                expected = self.desk.position(now)
                moved = not _same_track(self.desk_path, path) or abs(seconds - expected) > DESK_JUMP_S
                if moved:
                    self._end_open_blocks(self.desk_path, expected)
            if self.desk_path is None or not _same_track(self.desk_path, path):
                self._drop_audition(now)              # another track: what was shown for the last one goes
                touch = True                          # opening a track is a move too
            if touch or playing:
                self.desk_touched = now
            self.desk_path = path
            self.desk.set(seconds, playing, now)
            self.desk_seen = now

    def _end_open_blocks(self, path: str, seconds: float) -> None:
        ed = self.editor()
        # `path` may be what VirtualDJ sent (cut to 120 characters, letters with marks lost): it goes first.
        open_path = next((k[0] for k in ed.open if _same_track(path, k[0])), None)
        if open_path is None:
            return
        try:
            ed.stop(open_path, ed.show(open_path).grid.bar_at(seconds))
        except Exception:                             # a refused end (limits): the editor dropped it already
            pass

    def vdj_on_air(self) -> bool:
        f = self.follower
        return f is not None and not self.signal_lost(self.clock()) and any(d.playing and d.audible for d in f.feed.decks.values())

    def signal_lost(self, now: float) -> bool:
        """VirtualDJ was playing and does not report any more (closed, hung, the MIDI port gone)."""
        return self.follower is not None and self.transport.lost(now)

    def _position(self, now: float) -> float:
        return self.transport.running_on(now) if self.signal_lost(now) else self.transport.position(now)

    def _keep_playing(self, now: float) -> None:
        """VirtualDJ went silent: the autoloops take over in the last tempo; it is back: so is the show."""
        silent = self.signal_lost(now)
        if silent and self.pads_down:
            self.pads_down = frozenset()
            self.op.unplug(now)
        if silent and not self._silent and not self.autoloops.on:
            self.autoloops.on = self._rescue = True
        elif not silent and self._rescue:
            self.autoloops.on = self._rescue = False
        self._silent = silent

    def lines(self) -> list[dict]:
        """What the show reaches right now, for the lamps' row in Występ."""
        strips = self.ha if self.ha is not None and not self.ha.rehearsal else None
        if self.lamp_line is None and self.home_out is None and strips is None:
            return []
        out = []

        def row(name, ok, joining, why):                  # joining: just started, nobody has failed yet
            joining = joining and not ok
            out.append({"name": name, "ok": ok, "why": "" if ok or joining else why, "joining": joining})
        if self.lamp_line is not None:
            row("Lampy sceny", self.lamp_line.working, self.lamp_line.joining, self.lamp_line.why)
        for part in self.home_out.parts if self.home_out is not None else ():
            row(part.name, part.working, part.joining, "nie odpowiadają")
        if strips is not None:
            why = strips.why or "nie odpowiadają"
            row("Listwy", strips.active, strips.joining, f"{why}. Nowa sesja ruszy po ponownym włączeniu programu.")
        return out

    def home_shown(self) -> dict:
        """The home lamps as they are, not as the show would like them: what was really sent, dark where nothing went."""
        out, dark = dict(self.home.now), (0.0, 0.0, 0.0)
        for part in self.home_out.parts if self.home_out is not None else ():
            out |= {lamp["key"]: part.shown.get(lamp["key"], dark) for lamp in part.lamps}
        if self.ha is not None:
            from .ha import LAMPS
            out |= {lamp["home"]: self.ha.shown.get(lamp["home"], dark) for lamp in LAMPS.values() if lamp["home"] in out}
        return out

    def desk_active(self, now: float) -> bool:
        """Edycja's player drives the lights: it reports, VirtualDJ is not playing out loud, and it plays or you
        moved in it in the last DESK_IDLE_S (an Edycja left open on a paused track never keeps the lights)."""
        return (self._desk_fresh(now) and not self.vdj_on_air()
                and (self.desk.playing or now - self.desk_touched <= DESK_IDLE_S))

    def _desk_fresh(self, now: float) -> bool:
        return self.desk_path is not None and now - self.desk_seen <= DESK_STALE_S

    def audition_key(self, path: str, key: str, down: bool, now: float) -> None:
        """Show a key on the stage without recording it (the editor's player must be on this track)."""
        from .editor import ACTIONS, audition_item
        with self.lock:
            if self._desk_fresh(now) and _same_track(self.desk_path, path):
                self.desk_touched = now               # a key is a move: it takes the lights back after idling
            if not (self.desk_active(now) and _same_track(self.desk_path, path)):
                raise LookupError("klawisze podglądasz, gdy Edycja gra ten utwór (albo stoi na nim na pauzie)")
            action = ACTIONS.get(key)
            if action is None:
                raise KeyError(key)
            if not down:
                if action["kind"] == "hold" and key in self.audition:
                    item, pressed, _ = self.audition[key]
                    if action["effect"] == "hit" and now - pressed < TAP_PREVIEW_S:
                        self.audition[key] = (item, pressed, TAP_PREVIEW_S)
                    else:
                        self._end_audition(key, now)
                return
            show = self.editor().show(self.desk_path)
            bar = show.grid.bar_at(self.desk.position(now))
            item, slot, limit = audition_item(key, bar, show.grid)
            self.audition[slot] = (item, now, limit)

    def audition_fade(self, path: str, group: str, level: float | None, now: float) -> None:
        """A brightness slider held in Edycja, shown on the stage over the show's own "Jasność"; None lets it go."""
        from .mixer import GROUPS
        from .show import Item
        if group not in GROUPS or level is not None and (isinstance(level, bool) or not isinstance(level, (int, float))
                                                         or not 0 <= level <= 1):
            raise ValueError("suwak: głowy, PAR-y albo COB, od 0 do 100%")
        with self.lock:
            if self._desk_fresh(now) and _same_track(self.desk_path, path):
                self.desk_touched = now
            if not (self.desk_active(now) and _same_track(self.desk_path, path)):
                raise LookupError("suwaki działają, gdy muzyka gra w Edycji (albo stoi w niej na pauzie)")
            if level is None:
                self.audition.pop(f"fade:{group}", None)
                return
            self.audition[f"fade:{group}"] = (Item("reczne", "fade", 1.0, 100_000.0, {"from": level, "to": level, "groups": [group]}), now, None)

    def _end_audition(self, slot: str, at: float) -> None:
        """A held key goes."""
        self.audition.pop(slot)

    def clear_audition(self) -> None:
        with self.lock:
            self._drop_audition(self.clock())

    def _drop_audition(self, now: float) -> None:
        for slot in list(self.audition):
            try:
                self._end_audition(slot, now)
            except Exception:                         # no show any more: still forget the key
                self.audition.pop(slot, None)

    # ---- the light against the music
    def set_lead(self, changes: dict) -> None:
        """How many ms earlier (or later, below 0) the light comes than the music, on the stage and at home."""
        for name, value in changes.items():
            if name not in self.lead:
                raise ValueError(f"nie ma takiego ustawienia: {name}")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not abs(value) <= LEAD_MAX_MS:
                raise ValueError(f"światło wcześniej lub później: najwyżej {LEAD_MAX_MS} ms")
        with self.lock:
            self.lead = self.lead | {k: int(round(v)) for k, v in changes.items()}
            self._save_settings()

    def _save_settings(self) -> None:
        if self.settings_path is not None:
            part = self.settings_path.with_suffix(".tmp")
            part.write_text(json.dumps({"lead": self.lead, "pads": self.pads, "rhythm": self.rhythm_mode,
                                        "after_stop": self.after_stop, "strobe_timing": self.strobe_timing,
                                        "filter_fallback": self.filter_fallback}, indent=1), encoding="utf-8")
            part.replace(self.settings_path)

    def load_settings(self) -> None:
        from .pult import PADS, check_pad
        try:
            saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            return                                    # none yet, or a broken file: the light goes with the music
        if not isinstance(saved, dict):
            return
        if saved.get("rhythm") in ("auto", "a", "b"):
            self.rhythm_mode = saved["rhythm"]
        if saved.get("after_stop") in ("hold", "background", "blackout"):
            self.after_stop = saved["after_stop"]
        if saved.get("strobe_timing") in ("hz", "music"):
            self.strobe_timing = saved["strobe_timing"]
        self.filter_fallback = saved.get("filter_fallback") is True
        try:                                          # before set_lead, which writes both down again
            pads = [check_pad(pad["button"], pad["way"], self.buttons) for pad in saved["pads"]]
            if len(pads) == len(PADS):
                self.pads = pads
        except (ValueError, KeyError, TypeError):
            pass
        try:
            self.set_lead(saved["lead"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def _ahead(self, playing: bool) -> tuple[float, float]:
        """(stage, home) seconds ahead of the music; a paused track is shown exactly where it stands."""
        return (self.lead["stage"] / 1000, self.lead["home"] / 1000) if playing else (0.0, 0.0)

    def rhythm_status(self) -> dict:
        follower = self.follower
        state = (follower.rhythm_status(self.rhythm_mode) if follower is not None and hasattr(follower, "rhythm_status")
                 else {"mode": self.rhythm_mode, "deck": None, "pending": None, "telemetry": {}})
        return state | {"after_stop": self.after_stop, "lead": follower.lead if follower else None,
                        "strobe_timing": self.strobe_timing, "filter_fallback": self.filter_fallback}

    def set_rhythm(self, body: dict) -> dict:
        with self.lock:
            mode = body.get("mode", self.rhythm_mode)
            stop = body.get("after_stop", self.after_stop)
            timing = body.get("strobe_timing", self.strobe_timing)
            fallback = body.get("filter_fallback", self.filter_fallback)
            if (mode not in ("auto", "a", "b") or stop not in ("hold", "background", "blackout")
                    or timing not in ("hz", "music") or type(fallback) is not bool):
                raise ValueError("wybierz tryb rytmu, świateł po stopie i tryb strobo")
            self.rhythm_mode, self.after_stop = mode, stop
            self.strobe_timing = timing
            self.filter_fallback = fallback
            self._save_settings()
            return self.rhythm_status()

    def _deck_beat_gains(self, now: float) -> None:
        from .vdj_accents import accent_targets

        if self.follower is None:
            return
        elapsed = max(0.0, now - self._beat_gain_at) if self._beat_gain_at is not None else 0.0
        self._beat_gain_at = now
        weight = -math.expm1(-elapsed / 0.18)
        for number, deck in self.follower.feed.decks.items():
            target, targets = accent_targets(deck)
            current = self._beat_gain[number]
            value = current + weight * (target - current)
            self._beat_gain[number] = target if abs(value - target) < 0.001 else value
            before = self._deck_accents.get(number, {})
            accent = {}
            for kind, goal in targets.items():
                start = before.get(kind, 1.0)
                accent[kind] = goal if abs(goal - start) < .002 else start + weight * (goal - start)
            self._deck_accents[number] = accent
            filtered = (self._filter_response.step(number, deck, now, armed=self.filter_fallback)
                        if hasattr(deck, "filter_fx") else {})
            self._accent_gains[number] = {kind: gain * filtered.get(kind, 1.0) for kind, gain in accent.items()}

    def _set_strobe_pulse(self, show, seconds: float, playing: bool, now: float, gains=None) -> None:
        self._strobe_pulse = False
        if self.strobe_timing != "music" or show is None or not playing or "strobe" not in self.op.active(now):
            return
        from .beats import strobe_pulse
        track = show.track
        if not track.get("beats"):
            path = track.get("path")
            if not path:
                return
            path = self.canonical(path)
            found = self.audio_jobs.get(path)
            if found is None:
                self.read_audio(path)
                return
            if not getattr(found, "beats", None):
                return
            track = track | {"beats": found.beats}
        self._strobe_pulse = strobe_pulse(track, show.grid.bar_at(seconds), show.grid.seconds_per_bar, gains=gains)

    def preview_window(self):
        if self._preview_window is None:
            from .preview_window import PreviewWindow
            self._preview_window = PreviewWindow()
        return self._preview_window

    def visual_controls(self):
        if self._visual_controls is None:
            from .preview_window import VisualControls
            self._visual_controls = VisualControls()
        return self._visual_controls

    def _desk_base(self, now: float):
        """(frame, seconds, bar) of the editor's track where its player stands (paused too)."""
        seconds = self.desk.position(now) + self._ahead(self.desk.playing)[0]
        try:
            show = self.editor().show(self.desk_path)
        except Exception as error:                    # one bad show must never stop the lights
            self._broken(self.desk_path, f"pokaz tego utworu ma błąd ({error!r})")
            return {key: FixtureState() for key in self.rig.fixtures}, seconds, 1.0
        for slot, (_, pressed, limit) in list(self.audition.items()):
            if limit is not None and now - pressed > limit:     # a held key never outlives its limit
                self._end_audition(slot, pressed + limit)
        try:
            self._bar_s = show.grid.seconds_per_bar
            frame = render(show, self.rig, seconds, extra=[entry[0] for entry in self.audition.values()], clock=now if self.desk.playing else None)
        except Exception as error:                    # one bad show must never stop the lights
            self._broken(self.desk_path, f"pokaz tego utworu ma błąd ({error!r})")
            return {key: FixtureState() for key in self.rig.fixtures}, seconds, 1.0
        return frame, seconds, show.grid.bar_at(seconds)

    # ---- frames ----
    def frames(self, now: float) -> tuple[bytes, bytes]:
        """(simulator frame, lamp frame) for this moment."""
        with self.lock:
            if self.audition and (now - self.desk_seen > AUDITION_STALE_S
                                  or (self._desk_fresh(now) and not self.desk_active(now) and not self.vdj_on_air())):
                self._drop_audition(now)
            self._keep_playing(now)
            if self.desk_active(now):
                base, seconds, bar = self._desk_base(now)
                show = None
                if self.ha is not None and self.desk.playing:
                    try:
                        show = self.editor().show(self.desk_path)
                    except Exception:                 # noqa: BLE001 — _desk_base has told what is wrong with it
                        pass
                stage, home = self._ahead(self.desk.playing)
                self._rest(base, self.desk.playing)
                own = self._desk_home(seconds - stage + home)
                self._set_strobe_pulse(own and own[0], seconds, self.desk.playing, now)
                quiet = self._still_quiet(self.desk_path, own and own[0], bar)
                return self._finish(base, bar, seconds, now, ahead=self._show_ahead(show, seconds - stage + home, None), home=own, quiet=quiet)
            stage, at_home = self._ahead(self.transport.playing)
            seconds = self._position(now) + stage
            bar = self._looks_bar(seconds, now)
            beat_seconds = now                        # strobes go by real time: a deck running faster does not strobe faster
            clock, self._bar_s = now if self.transport.playing else None, self._grid().seconds_per_bar
            mix = self.mix
            self._deck_beat_gains(now)
            beside = self.follower.other(now) if self.follower is not None else None
            self._prepare_decks()
            free = self._free_track()
            track_show = self._track_show(free) if free else None
            rhythm = (self.follower.rhythm(now, self.rhythm_mode)
                      if self.follower is not None and hasattr(self.follower, "rhythm") and self.transport.playing else None)
            rhythm_other = bool(beside and rhythm == beside[0] and self._ready_show(beside[1]) is not None)
            main_deck = self.follower.lead if self.follower else None
            main_gain = self._beat_gain.get(main_deck, 1.0)
            main_mix = mix | {"beat_accents": not rhythm_other, "beat_gain": main_gain,
                              "accent_gain": self._accent_gains.get(main_deck)}
            if free and free != self.free_path:
                # A new track: its generated (or saved) show plays; without one the autoloops start.
                self.free_path = free
                if track_show is None:
                    self.autoloops.on = self.loops_by_itself = True
                elif self.loops_by_itself:            # the track before had no show, this one has
                    self.autoloops.on = self.loops_by_itself = False
            elif not free and self.loops_by_itself and self.follower is not None and self.follower.path:
                self.free_path, self.autoloops.on, self.loops_by_itself = None, False, False
            coming = None                             # the show whose next seconds are known
            playing_loop = self.autoloops.current(bar)
            if playing_loop is not None:
                ahead = self.motion_loops.offset_at(bar, mix["move_rate"], "loops")
                base = render_autoloop(self.autoloops.loop(*playing_loop), self.rig, bar, beat_seconds,
                                       bar + ahead if ahead else None, mix["move_size"], mix["strobe_rate"])
                if mix["auto"] != 1.0:                 # autoloops are the automation
                    for state in base.values():
                        state.intensity *= mix["auto"]
            elif self.backdrop:
                base = self._backdrop_frame()
            elif self.preview is None and not free:
                ahead = self.motion_show.offset_at(seconds, mix["move_rate"], "own")
                base = render(self.show, self.rig, seconds, mix=main_mix | {"motion_offset": ahead}, clock=clock)
                coming = self.show
            elif self.preview is None and track_show is not None:
                try:
                    ahead = self.motion_show.offset_at(seconds, mix["move_rate"], free)
                    base = render(track_show, self.rig, seconds, mix=main_mix | {"motion_offset": ahead}, clock=clock)
                    coming = track_show
                except Exception as error:            # one bad show must never stop the lights
                    self._broken(free, f"pokaz tego utworu ma błąd ({error!r})")
                    base = {key: FixtureState() for key in self.rig.fixtures}
            else:
                base = {key: FixtureState() for key in self.rig.fixtures}
            over = None
            if coming is not None and self.transport.playing:
                self._rest_strobe(base, free or "own", coming.grid.seconds_per_bar, now)
                over = self._over(beside, mix, now, rhythm_other=rhythm_other, split_rhythm=rhythm is not None) if beside else None
            if over is None:
                self.pour.forget()
            else:
                self.pour.into(base, over["frame"], over["share"], self.rig, now)
            strobe_show = over["show"] if over is not None and rhythm_other else track_show if free else self.show
            strobe_seconds = over["seconds"] if over is not None and rhythm_other else seconds
            strobe_deck = rhythm if over is not None and rhythm_other else main_deck
            self._set_strobe_pulse(strobe_show, strobe_seconds, self.transport.playing and not self._silent,
                                   now, self._accent_gains.get(strobe_deck))
            self._rest(base, self.transport.playing)
            if self.transport.playing and not self._silent:
                self._stop_at = None
            elif self._last_runtime_playing and not self.transport.playing and self.follower is not None:
                self._stop_at = now
            self._last_runtime_playing = self.transport.playing
            show_stop = (self._stop_at is not None and self.preview is None and not self.backdrop and playing_loop is None)
            if show_stop and self.after_stop == "background":
                progress = min(1.0, max(0.0, now - self._stop_at))
                for key, state in base.items():
                    target = 0.12 if self.rig.fixtures[key].kind in ("par", "par_uv") else 0.0
                    state.intensity = (1 - progress) * state.intensity + progress * target
                    state.strobe_hz, state.uv = 0.0, 0.0
                    if self.rig.fixtures[key].kind in ("laser", "fog"):
                        state.intensity = 0.0
            known = track_show if free else self.show
            quiet = self._still_quiet(free, known, known.grid.bar_at(seconds) if known is not None else bar)
            # The mixer is for the show: not over the head preview (Pozycje) or the looks' plain backdrop.
            return self._finish(base, bar, beat_seconds, now, seconds,
                                mixed=self.preview is None and not self.backdrop,
                                ahead=self._show_ahead(coming if self.transport.playing else None, seconds - stage + at_home, main_mix),
                                home=(coming, seconds - stage + at_home, mix, ()) if coming is not None else None, over=over,
                                quiet=quiet and (lambda later_bar: self.quiet is not None and self.quiet.lasts(free, known, later_bar)),
                                stop_dark=show_stop and self.after_stop == "blackout")

    # ---- the desk (pult.py)
    def _on_deck(self, now: float):
        """(track, its show, bar) the lights follow now; the show is None when nobody knows it."""
        if self.desk_active(now):
            try:
                show = self.editor().show(self.desk_path)
            except Exception:                         # noqa: BLE001 — _desk_base has told what is wrong with it
                return self.desk_path, None, 1.0
            return self.desk_path, show, show.grid.bar_at(self.desk.position(now) + self._ahead(self.desk.playing)[0])
        free = self._free_track()
        show = self._track_show(free) if free else self.show
        seconds = self._position(now) + self._ahead(self.transport.playing)[0]
        return free, show, show.grid.bar_at(seconds) if show is not None else 1.0

    def quiet_until_drop(self, on: bool, now: float) -> None:
        """Everything but Hue goes dark; at the start of the next drop the light comes back by itself."""
        from .pult import Quiet, knows_drops, section_at
        with self.lock:
            if not on:
                self.quiet = None
                return
            track, show, bar = self._on_deck(now)
            if not knows_drops(show):
                raise ValueError("nie znam dropów tego utworu")
            self.quiet = Quiet(track, section_at(show, bar))

    def _still_quiet(self, track, show, bar: float) -> bool:
        if self.quiet is not None and not self.quiet.step(track, show, bar):
            self.quiet = None
        return self.quiet is not None

    def buttons_now(self, now: float) -> list[dict]:
        """Every button of the desk with its state, for whoever shows them (the Stream Deck, the pads' window)."""
        with self.lock:
            status = self.op.status(now)
            quiet, loop = self.quiet is not None, self.autoloops.on and not self.loops_by_itself and not self._rescue
            name = self.autoloops.status(self._looks_bar(self._position(now), now))["name"] if loop else None
        out = []
        for key, about in self.buttons.items():
            group, _, which = key.partition(":")
            on, text = False, ""
            if key in status["holds"]:
                hold = status["holds"][key]
                on = hold["on"]
                text = f"przerwa {math.ceil(hold['pause_s'])} s" if not on and hold["pause_s"] > 0 else "włączone" if on else ""
            elif key == "quiet":
                on, text = quiet, "do dropu" if quiet else ""
            elif key == "loop":
                on, text = loop, name or ""
            elif group == "mute":
                on = which in status["muted"]
                text = "wyciszone" if on else "gra"
            elif group in ("palette", "heads"):
                on = status[group] == which
            out.append({"id": key, **about, "on": on, "text": text,
                        "state": "on" if on else "pause" if text.startswith("przerwa") else "off"})
        return out

    def pult(self, name: str, do: str, now: float, wired: bool = False) -> tuple[bool, str | None]:
        """Press a button of the desk from outside the page: (is it on now, why it was refused or None)."""
        from .pult import DOES
        if name not in self.buttons:
            raise ValueError(f"nie ma takiego przycisku: {name}")
        if do not in DOES:
            raise ValueError(f"„do”: jedno z {', '.join(DOES)}")
        if name in self.op.limits:
            with self.lock:
                on = name in self.op.active(now)
                latched = on and self.op.holds[name].latched
                reason = None
                if do == "keep":
                    self.op.keepalive(name, now)
                elif do == "up":
                    if on and not latched:
                        self.op.release(name, now)
                elif do == "off" or do == "toggle" and on or do == "down" and latched:
                    self.op.release(name, now)
                else:
                    reason = self.op.press(name, now, latch=do != "down", wired=wired and do == "down")
                return name in self.op.active(now), reason
        if do in ("keep", "up"):
            return self._is_on(name), None
        want = {"on": True, "off": False}.get(do, not self._is_on(name))
        group, _, which = name.partition(":")
        try:
            if name == "quiet":
                self.quiet_until_drop(want, now)
            elif name == "loop":                      # every press is another one; "off" goes back to the show
                self.leave_loops() if do == "off" else self.another_loop()
            elif do != "off" and name == "loop_off":
                self.leave_loops()
            elif do != "off" and name == "let_go":
                self.let_go_of_everything(now)
            elif group == "mute":
                with self.lock:
                    self.op.mute(which, want)
            elif group in ("palette", "heads"):
                with self.lock:
                    if want or self._is_on(name):
                        self.op.set(**{group: which if want else None})
        except ValueError as error:
            return self._is_on(name), str(error)
        return self._is_on(name), None

    def _is_on(self, name: str) -> bool:
        group, _, which = name.partition(":")
        return {"quiet": self.quiet is not None, "loop": self.autoloops.on and not self.loops_by_itself and not self._rescue,
                "mute": which in self.op.muted, "palette": self.op.palette == which, "heads": self.op.heads == which}.get(group, False)

    def set_pad(self, number, button: str | None, way: str) -> None:
        """What a pad does from now on."""
        from .pult import check_pad
        if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= len(self.pads):
            raise ValueError("nie ma takiego padu")
        pad = check_pad(button, way, self.buttons)
        with self.lock:
            self.op.unplug(self.clock())              # what it held under the old name
            self.pads[number - 1] = pad
            self._save_settings()

    def pad(self, number: int, down: bool, now: float) -> None:
        """A pad of the controller was pressed or let go (VirtualDJ tells). It never stops the lights or the music's time."""
        if down == (number in self.pads_down):
            return                                    # said twice, or VirtualDJ's first word: "nothing is pressed"
        self.pads_down = self.pads_down | {number} if down else self.pads_down - {number}
        does = self.pads[number - 1]
        if does["button"] is None or not down and does["way"] == "click":
            return
        do = "toggle" if does["way"] == "click" else "down" if down else "up"
        try:
            _, reason = self.pult(does["button"], do, now, wired=True)
        except Exception as error:                    # noqa: BLE001
            reason = f"błąd ({error!r})"
        if reason:
            self._pad_said = (f"{self.buttons[does['button']]['label']}: {reason}", now)

    def another_loop(self) -> None:
        """A loop instead of the show; the next one when loops play already."""
        with self.lock:
            if not self.autoloops._slots():
                raise ValueError("nie ma żadnego loopa")
            self.loops_by_itself = self._rescue = False
            self.autoloops.next()
            self.autoloops.on, self.autoloops.phrase = True, None

    def leave_loops(self) -> None:
        with self.lock:
            self._leave_loops()

    def _leave_loops(self) -> None:
        """Back to the show. Where there is none (or VirtualDJ is silent) the loops start again by themselves."""
        if self.autoloops.on and not self.loops_by_itself and not self._rescue:
            self.autoloops.stop()
            self.free_path, self._silent = None, False

    def let_go_of_everything(self, now: float) -> None:
        """"Puść wszystko": back to the show at once, whatever is held, switched on, muted or shown instead of it."""
        with self.lock:
            self.op.let_go(now)
            self.looks.clear()
            self.quiet = self.preview = None
            self._leave_loops()

    def _rest(self, base: dict, playing: bool) -> None:
        """While the music stands, no smoke and no laser of the show stays on; a laser key that is held still shows.
        A laser switched on in Występ goes out when the music stops (nobody leaves it on for the night)."""
        if self._was_playing and not playing:
            for key in self.op.lasers:
                if key in self.op.holds and self.op.holds[key].latched:
                    del self.op.holds[key]
        self._was_playing = playing
        if playing:
            return
        held = {entry[0].params.get("laser") for entry in self.audition.values()}
        for key, state in base.items():
            if self.rig.fixtures[key].kind in ("fog", "laser") and key not in held:
                state.intensity = 0.0

    # ---- two decks at once
    def _over(self, beside: tuple, mix: dict, now: float, *, rhythm_other=False, split_rhythm=False) -> dict | None:
        """The show of the deck that does not lead, at its own place in its own track; None: nothing to pour in."""
        deck, path, seconds, share = beside
        seconds += self._ahead(self.transport.playing)[0]
        show = self._ready_show(path)
        if show is None:
            return None
        try:
            mix = mix | {"beat_gain": self._beat_gain[deck], "accent_gain": self._accent_gains.get(deck), "allow_laser_only": False}
            accent_mix = mix | {"beat_accents": False} if split_rhythm else mix
            frame = render(show, self.rig, seconds, mix=accent_mix)
            rhythm_frame = (render(show, self.rig, seconds, mix=mix) if rhythm_other and show.track.get("sense")
                            and show.track.get("beats") and not show.track.get("auto_mute") else None)
        except Exception as error:                    # noqa: BLE001 — a bad show beside never stops the leading one
            path = self.canonical(path)
            self.track_errors[path], self.track_shows[path] = f"pokaz tego utworu ma błąd ({error!r})", None
            return None
        home = self._home_own((show, seconds, mix, ()), now)
        if rhythm_frame is not None:
            self.pour.soften(path, frame, now, home, rhythm_frame=rhythm_frame)
        else:
            self.pour.soften(path, frame, now, home)
        return {"show": show, "seconds": seconds, "share": share, "frame": frame,
                "mix": mix if rhythm_other else accent_mix}

    def _rest_strobe(self, base: dict, track: str, seconds_per_bar: float, now: float) -> None:
        """The pause after a strobe holds across tracks too: the next show's strobe waits it out as a steady light.
        The owner's own strobes neither wait nor make the others wait."""
        flashing = [state for state in base.values() if (state.strobe_hz > 0 or state.music_strobe) and not state.own_strobe]
        if not flashing:
            return
        last = self._strobed
        if last is not None and last[0] != track and 0 <= now - last[1] < STROBE_MIN_GAP_BARS * seconds_per_bar:
            for state in flashing:
                state.music_strobe = False
                state.strobe_hz, state.intensity = 0.0, STROBE_ON_FRACTION
            return
        self._strobed = (track, now)

    def _ready_show(self, path: str):
        """A track's show if it is loaded; else None, and it is made in the background."""
        if self.follower is not None and _same_track(path, self.follower.track_path):
            return self.show
        path = self.canonical(path)
        if self.proposal_preview and _same_track(path, self.proposal_preview):
            return self._track_show(path)
        if path not in self.track_shows:
            self._prepare(path)
        return self.track_shows.get(path)

    def _prepare_decks(self) -> None:
        """What lies on the decks gets its show before it is heard: making one takes up to a third of a second."""
        if self.follower is None:
            return
        for deck in self.follower.feed.decks.values():
            if deck.path and deck.path != self.follower.path:
                self._ready_show(deck.path)

    def _prepare(self, path: str) -> None:
        if path in self._making:
            return
        self._making.add(path)
        stamp = self._forgot

        def work():
            show = why = None
            try:
                show = self._make_show(path)
                if show is not None:                  # the first look at a show reads its pieces from the disk
                    for section in show.track.get("sections") or [{"start_bar": 1}]:
                        render(show, self.rig, show.grid.seconds_at(section["start_bar"]) + 0.01)
            except Exception as error:                # noqa: BLE001 — unreadable file, bad sections...
                why = f"nie da się wczytać pokazu ({error!r})"
            with self.lock:
                self._making.discard(path)
                if stamp == self._forgot and path not in self.track_shows:
                    self.track_shows[path] = show
                    if why:
                        self.track_errors[path] = why

        threading.Thread(target=work, name="show", daemon=True).start()

    def bar_of(self, path: str, seconds: float) -> float | None:
        """The bar of a track at this second; None: its beat grid is not known (yet)."""
        show = self._ready_show(path)
        grid = show.grid if show is not None else self._find(path)
        return grid.bar_at(seconds) if grid is not None else None

    def _mixing(self) -> dict | None:
        """Both decks on air: what each plays and how much of its show is seen (for Występ)."""
        f = self.follower
        if f is None or len(f.on_air()) < 2 or self._silent:
            return None
        decks = []
        for n in f.on_air():
            path = self.canonical(f.feed.decks[n].path)
            decks.append({"deck": n, "name": Path(path.replace("\\", "/")).name, "lead": n == f.lead,
                          "share": round(f.seen(n), 3), "show": self._ready_show(path) is not None})
        return {"decks": decks, "faders": f.feed.faders_known}

    def _show_ahead(self, show, seconds: float, mix: dict | None):
        """The show some seconds from now, for lamps that need their order early; None when nobody can know."""
        if show is None or self.ha is None:
            return None
        return lambda later: (render(show, self.rig, seconds + later, **({"mix": mix} if mix else {})),
                              show.grid.bar_at(seconds + later), seconds + later, show.grid.seconds_per_bar / 4, show)

    def _desk_home(self, seconds: float):
        """What the home lamps need to play the editor's track; None: its show cannot be read."""
        try:
            show = self.editor().show(self.desk_path)
        except Exception:                             # noqa: BLE001 — _desk_base has told what is wrong with it
            return None
        return show, seconds, None, [entry[0] for entry in self.audition.values()]

    def preview_ambient(self, frame: dict, ambient: dict) -> dict:
        dark = laser_only(frame)
        if dark:
            ambient = dict.fromkeys(self.home.now, (0.0, 0.0, 0.0))
        return {"home": self.home.bytes(self.home.target(frame, ambient)), "laser_only": dark}

    def _home_own(self, home, now: float) -> dict:
        """The home lamps' own part of the show (home_show.py) under the operator's hand; {}: they follow the stage,
        as they do under looks, a flash or a head preview. Mutes and the dark come after it (_home_hand)."""
        if home is None or self.preview is not None or "flash" in self.op.active(now) \
                or any(not entry.hidden for entry in self.looks.active.values()):
            return {}
        show, seconds, mix, extra = home
        colours = None
        if self.op.palette:
            from .effects import color
            from .palettes import PALETTES
            chosen = PALETTES[self.op.palette]
            colours = [color(c) for c in dict.fromkeys([*chosen["par_colors"], *chosen["head_colors"]])][:3]
        try:
            own = self.home_show.shine(show, show.grid.bar_at(seconds), now=now, mix=mix, extra=extra, colours=colours)
        except Exception as error:                    # noqa: BLE001 — never a reason to stop the lights
            if self._home_told != repr(error):
                self._home_told = repr(error)
                print(f"Światła domowe idą za sceną: {error!r}", flush=True)
            return {}
        return {key: tuple(self.op.master * v for v in rgb) for key, rgb in own.items()}

    def _finish(self, base: dict, bar: float, beat_seconds: float, now: float, seconds: float | None = None,
                mixed: bool = False, ahead=None, home=None, over: dict | None = None, quiet=False,
                stop_dark: bool = False):
        """Head preview, looks, the live mixer (mixed: not while Edycja plays) and the operator over a frame. quiet: "Cisza do dropu" (or what tells it for a later bar);
        (simulator frame, lamp frame). Under self.lock."""
        if self.preview is not None:
            params = self.preview | {"level": 0.9, "color": "#ffffff"}
            preview_bar = bar if seconds is None else self._preview_bar(seconds, now)
            EFFECTS["move"](Ctx(self.rig, base, params, preview_bar, None))
        state = self._layers(base, bar, beat_seconds, now, mixed, bool(quiet))
        lasers = laser_only(state)
        if stop_dark or lasers:
            darken(state, self.rig, keep_lasers=lasers and not stop_dark)
        self.warden.step(state, self.rig, now, self._bar_s)
        if stop_dark or lasers:
            darken(state, self.rig, keep_lasers=lasers and not stop_dark)
        # The operator's strobe switches the lamps on and off itself: the home lamps wait it out.
        own = self._home_own(home, now)
        if over is not None:
            own = pour_home(own, self.pour.soft_home, over["share"], self._follow)
        own, closed = self._home_hand(own, now, mixed, bool(quiet))
        if stop_dark or lasers:
            own, closed = dict.fromkeys(self.home.now, (0.0, 0.0, 0.0)), True
            self.home.now.update(own)
        else:
            self.home.step(state, now, hold="strobe" in self.op.active(now) and not closed, own=own)
        if self.home_out is not None:
            self.home_out.see(self.home.now)
        if self.ha is not None:
            self.ha.see(state, now, own)
            if blackout := getattr(self.ha, "blackout", None):
                blackout(stop_dark or lasers)
            self._ha_ahead(ahead if not stop_dark else None, now, mixed, home, over, quiet, closed)
        if self.subscribers:
            colors = sorted(((s.intensity, key, s.color) for key, s in state.items()
                             if s.intensity > 0.015 and self.rig.fixtures[key].kind not in ("laser", "fog")), reverse=True)
            self._visual_colors = list(dict.fromkeys("#" + "".join(f"{round(min(1.0, max(0.0, c)) * 255):02x}" for c in rgb)
                                                    for _, _, rgb in colors))[:3]
            self._visual_hit = round(colors[0][0], 3) if colors else 0.0
            self._visual_only = lasers
            from .visual_cues import programmed_dark
            programmed = False
            if home is not None and not colors:
                show, _, _, extra = home
                programmed = any(item.effect == "blackout" for item in extra) or programmed_dark(show, self.rig, bar)
            self._visual_dark = bool(stop_dark or quiet or "blackout" in self.op.active(now) or programmed)
        sim = to_dmx(state, self.rig, self.sim_cal, self.head_ways)
        lamps = guard(to_dmx(state, self.rig, self.cal, self.lamp_ways), self.cal, self.rig)
        if self.smoke is not None and self.rig.fog:
            self.smoke.step(lamps[self.rig.fixtures[self.rig.fog].start + self.cal["fog"]["channel"] - 2] / 255, now)
        return sim, lamps

    def _home_hand(self, own: dict, now: float, mixed: bool, quiet: bool) -> tuple[dict, bool]:
        """(the home lamps' colours after the desk, is the desk keeping them dark): a blackout and a muted "Dom" take
        them all, "Cisza do dropu" all but Hue."""
        from .pult import KEPT
        dark = dict.fromkeys(self.home.now, (0.0, 0.0, 0.0))
        if "blackout" in self.op.active(now) or mixed and "home" in self.op.muted:
            return dark, True
        if not quiet:
            return own, False
        for lamp in self.home.lamps:
            if lamp["kind"] in KEPT:
                key = lamp["key"]
                dark[key] = own.get(key) or self._follow.get(key) or self.home.now[key]
        return dark, True

    def _layers(self, base: dict, bar: float, beat_seconds: float, now: float, mixed: bool, quiet: bool = False) -> dict:
        """Looks, the live mixer and the operator over the show's frame. What the home lamps would follow, before the
        desk mutes or darkens anything, is left in self._follow."""
        self.looks.apply(base, self.rig, bar, beat_seconds, now, self.mix["strobe_rate"] if mixed else 1.0)
        if mixed:
            from .mixer import apply_groups
            apply_groups(base, self.mix)              # before the operator: the safety rules come last
        apply_toggles(base, self.op, self.rig)
        self._follow = self.home.target(base) if self.home.lamps else {}
        muted = self.op.muted if mixed else self.op.muted & {"lasers"}       # in Edycja you see the show itself
        state = apply_hands(base, self.op, self.rig, now, muted, quiet,
                            strobe_pulse=self._strobe_pulse if self.strobe_timing == "music" else None)
        if self.rig.fog and "fog" in self.op.active(now):
            state[self.rig.fog].intensity *= self.mix["fog"]
        return state

    def _ha_ahead(self, ahead, now: float, mixed: bool, home=None, over: dict | None = None, quiet=False, closed: bool = False) -> None:
        """What the strips will need in a moment; a problem here only means they follow without the head start."""
        def frame(later):
            base, bar, seconds, beat, show = ahead(later)
            still = quiet(bar) if callable(quiet) else bool(quiet)
            own = self._home_own((show, seconds, home[2], home[3]) if home else None, now)
            if over is None:
                state = self._layers(base, bar, seconds, now, mixed, still)
                return state, beat, self._home_hand(own, now, mixed, still)[0], laser_only(state)
            at = over["seconds"] + later
            pour_once(base, render(over["show"], self.rig, at, mix=over["mix"]), over["share"], self.rig)
            state = self._layers(base, bar, seconds, now, mixed, still)
            theirs = self._home_own((over["show"], at, over["mix"], ()), now)
            own = pour_home(own, theirs, over["share"], self._follow)
            return state, beat, self._home_hand(own, now, mixed, still)[0], laser_only(state)
        if not closed and self.op.active(now) & {"strobe", "flash"}:     # a moment of the operator's: the strips keep their colour
            return
        try:
            self.ha.look(None if ahead is None or self.preview is not None else frame)
        except Exception as error:                    # noqa: BLE001 — never a reason to stop the lights
            self.ha.look(None)
            if self._ha_told != repr(error):
                self._ha_told = repr(error)
                print(f"Listwy bez wyprzedzenia: {error!r}", flush=True)

    def set_preview(self, spec: dict | None, now: float) -> None:
        """Show a head move instead of the show (None = back to the show)."""
        checked = check_move(spec) if spec is not None else None
        with self.lock:
            self.preview, self.preview_t0 = checked, now

    def _free_track(self) -> str | None:
        """Path of the track VirtualDJ plays when it is not the show's own track."""
        f = self.follower
        if f is None or f.path is None or f.on_show_track():
            return None
        return f.path

    def _grid(self):
        """Beat grid of what plays: the show's, else the VirtualDJ track's (database, else deck tempo)."""
        free = self._free_track()
        if free is None:
            return self.show.grid
        show = self._track_show(free)
        if show is not None:
            return show.grid
        grid = self._find(free)
        if grid is None:
            grid = Grid(bpm=self.follower.bpm() or self.show.grid.bpm, first_beat=0.0)
        return grid

    def refresh_tracks(self) -> bool:
        """Read again the VirtualDJ databases that changed; True: there is something new. Never under self.lock.
        A disk may be connected after the program started, and VirtualDJ may scan a track meanwhile. A database that
        is away or half-written keeps the tracks it gave before."""
        from .vdj_db import load_tracks
        with self._dbs_lock:
            away, fresh = [], False
            for db in map(Path, self.library_dbs):
                try:
                    stat = db.stat()
                except OSError:
                    away.append(db)
                    continue
                stamp = (stat.st_mtime_ns, stat.st_size)
                if db in self._dbs_read and self._dbs_read[db][0] == stamp:
                    continue
                try:
                    self._dbs_read[db] = (stamp, load_tracks(db))
                    fresh = True
                except Exception:                     # noqa: BLE001 — VirtualDJ is writing it: next time
                    continue
            self.dbs_away = away
            if not fresh:
                return False
            tracks: dict = {}
            own = Path(self.music.database) if self.music is not None else None
            read = [db for db in map(Path, self.library_dbs) if db in self._dbs_read and db != own]
            for db in reversed(read):                 # the first base wins; what was heard from plain folders joins below
                tracks |= self._dbs_read[db][1]
            with self.lock:
                if not read:
                    tracks = self.from_vdj
                self.from_vdj = tracks
                self.tracks = {**(self.music.tracks() if self.music is not None else {}), **tracks}
                self.grids = {key: track.grid for key, track in self.tracks.items()}
                self.found.clear()
                self._forgot += 1                     # a show being made now does not know the new tracks
                for path in [p for p, show in self.track_shows.items() if show is None and p not in self.track_errors]:
                    del self.track_shows[path]
            self._library_at = -1e9
            return True

    def watch_tracks(self, every: float = 10.0) -> None:
        """Looks at the databases every few seconds, in the background."""
        def work():
            while True:
                time.sleep(every)
                try:
                    if self.refresh_tracks():
                        print(f"Baza VirtualDJ wczytana ponownie: siatka rytmu znana dla {len(self.grids)} utworów.", flush=True)
                except Exception as error:            # noqa: BLE001 — the lights go on with the tracks known so far
                    print(f"Nie udało się sprawdzić bazy VirtualDJ ({error!r}).", flush=True)
        threading.Thread(target=work, name="vdj-base", daemon=True).start()

    def library(self):
        from .proposals import Library
        return Library(self.tracks, self.shows_dir, self.analysis_dir, self.rig, self.autoloops.bank)

    def take_music(self) -> None:
        """A track was heard: called by the listening thread."""
        with self.lock:
            self._take_music()

    def _take_music(self) -> None:
        """Under self.lock. The tracks heard from plain folders join the others; VirtualDJ's grid wins."""
        from . import vdj_db
        self.tracks = {**self.music.tracks(), **self.from_vdj}
        self.grids = {key: track.grid for key, track in self.tracks.items()}
        vdj_db._FOUND.clear()
        self._music_revision += 1
        self._library_at = -1e9

    def fix_grid(self, path: str, how: str) -> None:
        """Under self.lock. The owner's correction of a grid we heard, also in the show he already has."""
        from .analysis import track_slug
        if self.music is None:
            raise ValueError("rytm tego utworu pochodzi z VirtualDJ: popraw go tam")
        path = self.canonical(path)
        saved = Path(self.shows_dir) / f"{track_slug(path)}.json"
        if saved.is_file() and how in ("double", "halve"):
            raise ValueError("ten utwór ma już zapisany pokaz, a jego klocki liczą się w taktach: tempo zmienia się przed pierwszą poprawką")
        grid = self.music.fix(path, how)
        self._take_music()
        if saved.is_file():
            data = json.loads(saved.read_text(encoding="utf-8")) | {"first_beat": grid.first_beat}
            data["track"].pop("beats", None)               # the hits were counted on the old grid
            part = saved.with_name(saved.name + ".tmp")
            part.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            part.replace(saved)
        self.forget_track(path)

    def playlist_review_frame(self, path: str, version: str, bar: float) -> dict:
        """Render a reviewed show without changing the transport, preview selection, or physical outputs."""
        from .analysis import _manual_path
        from .vdj_db import find

        if not math.isfinite(bar) or bar < 1:
            raise ValueError("podaj takt od 1")
        lib = self.library()
        track = find(lib.tracks, path)
        if track is None:
            raise ValueError("tego utworu nie ma w bibliotece z siatką rytmu")
        path = track.path or path
        original = version == "original"
        watched = [lib._saved(path), _manual_path(lib.analysis_dir, path)] if original else [lib._proposal(path)]

        def revision(file):
            try:
                stamp = file.stat()
                return stamp.st_mtime_ns, stamp.st_size, stamp.st_ino
            except FileNotFoundError:
                return None

        with self.review_frame_lock:
            key = (path, version, tuple(map(revision, watched)), self._forgot if original else None)
            if self.review_frame_cache is None or self.review_frame_cache[0] != key:
                # This cache may memoize palette samples independently of the Home output loop.
                from .home_show import HomeShow
                self.review_frame_cache = (key, lib.review_show(path, version), HomeShow(self.home.lamps, self.rig))
            _, show, home = self.review_frame_cache
            if bar >= max((s["end_bar"] for s in show.track.get("sections", [])), default=math.inf):
                raise ValueError("takt wykracza poza utwór")
            frame = render(show, self.rig, show.grid.seconds_at(bar))
            ambient = home.shine(show, bar, now=time.monotonic())
            return {"bar": bar, "dmx": base64.b64encode(to_dmx(frame, self.rig, self.sim_cal)).decode(),
                    **self.preview_ambient(frame, ambient)}

    def canonical(self, path: str) -> str:
        """The track's path as the VirtualDJ database has it (VirtualDJ may send it cut or mangled)."""
        from .vdj_db import find
        track = find(self.tracks, path)
        return track.path if track is not None and track.path else path

    def _broken(self, path: str, why: str) -> None:
        """Stop using a track's show; the autoloops take over."""
        path = self.canonical(path)
        self.track_errors[path] = why
        self.track_shows[path] = None
        self.track_shows.pop("proposal:" + path, None)
        if self.proposal_preview and _same_track(self.proposal_preview, path):
            self.proposal_preview = None
        self.autoloops.on = self.loops_by_itself = True

    def _track_show(self, path: str, proposal: bool = True):
        """The show for a VirtualDJ track: a proposal being previewed, your saved one, else generated."""
        path = self.canonical(path)
        try:
            return self._load_track_show(path, proposal)
        except Exception as error:                    # unreadable file, bad sections...: play the autoloops
            self._broken(path, f"nie da się wczytać pokazu ({error!r})")
            return None

    def _load_track_show(self, path: str, proposal: bool):
        if proposal and self.proposal_preview and _same_track(path, self.proposal_preview):
            key = "proposal:" + path
            lib = self.library()
            target = lib._proposal(path)
            stamp = target.stat().st_mtime if target.is_file() else None
            cached = self.track_shows.get(key)
            if cached is None or cached[0] != stamp:
                shown = lib.proposal_show(path)
                self.track_shows[key] = (stamp, shown and made_safe(shown, self.rig)[0])
            if self.track_shows[key][1] is not None:
                return self.track_shows[key][1]
        if path not in self.track_shows:
            self.track_shows[path] = self._make_show(path)
        return self.track_shows[path]

    def _make_show(self, path: str):
        """Your saved show of the track, else a generated one; None: the track is not in VirtualDJ's databases."""
        from .analysis import load_sections, track_slug
        from .generate import generate
        from .vdj_db import find
        saved = Path(self.shows_dir) / f"{track_slug(path)}.json"
        if saved.is_file():
            show, left_out = made_safe(load_show(saved), self.rig)
            if left_out:
                print(f"Pokaz „{saved.name}” łamie zasady: gra bez {len(left_out)} klocków ({', '.join(sorted({i.effect for i in left_out}))}).", flush=True)
            return show
        track = find(self.tracks, path)
        if track is None:
            return None
        from .audio import load_energy
        energy = load_energy(self.analysis_dir, track)
        if energy is None:
            self.read_audio(path)
        sections = load_sections(self.analysis_dir, path, track, energy)
        show = generate(path, sections, track.grid, self.rig, self.autoloops.bank, self.style)
        from . import beats
        heard = beats.load(self.analysis_dir, path, track.grid)
        if heard is None:
            self.read_audio(path)              # the hits join in as soon as the track was listened to
        else:
            show.track |= {"sense": beats.DEFAULT, "beats": heard, "auto_strobe_music": True}
        from .dynamics import plan
        plan(show, self.rig)
        return show

    def read_audio(self, path: str) -> None:
        """Read a track's audio in the background (never on the light thread); when done, a generated
        show for it is made again so it can use the breaks heard in the audio."""
        from .audio import compute_energy
        from .vdj_db import find
        path = self.canonical(path)
        track = find(self.tracks, path)
        if track is None or path in self.audio_jobs:
            return

        def update(phase, completed=None, total=None):
            self.analysis_progress[path] = {"phase": phase, "completed": completed, "total": total}

        def work():
            from . import beats
            update("rhythm")
            heard = beats.load(self.analysis_dir, path, track.grid, make=True,
                               progress=lambda step, a, b: update("rhythm", a, b) if step == "decode" else None)
            update("energy")
            try:
                energy = compute_energy(self.analysis_dir, track, progress=lambda a, b: update("energy", a, b))
            except OSError:
                energy = None                   # the cache volume can disappear after reading the audio
            if energy is None and heard is None:
                with self.lock:
                    update("unavailable")
                    self.audio_jobs.pop(path, None)   # not read (its disk is away): the next time tries again
                return
            with self.lock:
                job.beats = heard
                from .analysis import track_slug
                generated = not (Path(self.shows_dir) / f"{track_slug(path)}.json").is_file()
                editing = getattr(self, "_editor", None) is not None and any(
                    _same_track(p, path) for p, _ in self._editor.open)
                if generated and not editing:
                    self._forgot += 1
                    self.track_shows.pop(path, None)
                update("ready")

        job = threading.Thread(target=work, name="audio", daemon=True)
        self.audio_jobs[path] = job
        update("queued")
        job.start()

    def read_melody(self, path: str) -> str:
        """Request the deeper analysis used for comparing refrains, outside the render lock."""
        from .audio import _stamp
        from .hearing import compute_heard
        from .vdj_db import find

        path = self.canonical(path)
        track = find(self.tracks, path)
        if track is None:
            return "unavailable"
        status, previous_stamp = self.melody_jobs.get(path, (None, None))
        if status == "pending":
            return status
        try:
            stamp = _stamp(track)
        except OSError:
            return "unavailable"
        if status == "unavailable" and previous_stamp == stamp:
            return status
        self.melody_jobs[path] = ("pending", stamp)

        def work():
            result = None
            try:
                result = compute_heard(self.analysis_dir, track)
            except OSError:
                pass
            finally:
                with self.lock:
                    self.melody_jobs[path] = ("ready" if result else "unavailable", stamp)

        threading.Thread(target=work, name="melody", daemon=True).start()
        return "pending"

    def editor(self):
        if getattr(self, "_editor", None) is None:
            from .editor import Editor
            self._editor = Editor(self)
        return self._editor

    def forget_track(self, path: str | None = None) -> None:
        """Drop cached shows (after an edit) so the next frame loads them again."""
        self._forgot += 1
        if path is None:
            self.track_shows.clear()
            self.track_errors.clear()
        else:
            path = self.canonical(path)
            self.track_shows.pop(path, None)
            self.track_shows.pop("proposal:" + path, None)
            self.track_errors.pop(path, None)
        if getattr(self, "_editor", None) is not None:
            if path is None:
                self._editor.open.clear()
            else:
                self._editor.drop_open(path)

        if path is not None and _same_track(path, self.show.track.get("path", "")):
            self.own_show()

    def own_show(self) -> None:
        """The show the program starts with, as it was last saved in Edycja (or accepted): that one goes first."""
        from .analysis import track_slug
        saved = Path(self.shows_dir) / f"{track_slug(self.show.track['path'])}.json"
        try:
            if saved.is_file():
                self.show = made_safe(load_show(saved), self.rig)[0]
        except Exception as error:                    # noqa: BLE001 — a spoilt file: the one it started with plays on
            print(f"Pokaz „{saved.name}” nie da się wczytać ({error!r}).", flush=True)

    def _find(self, path: str):
        if path not in self.found:
            from .vdj_db import find
            self.found[path] = find(self.grids, path)
        return self.found[path]

    def _track(self, now: float) -> dict | None:
        f = self.follower
        if f is None or f.path is None:
            return None
        if f.on_show_track():
            return {"name": Path(f.path.replace("\\", "/")).name, "bpm": round(self.show.grid.bpm, 2),
                    "grid": True, "show": True}
        show = self._track_show(f.path)
        known = show is not None or self._find(f.path) is not None
        out = {"name": Path(f.path.replace("\\", "/")).name, "bpm": round(self._grid().bpm, 2),
               "grid": known, "show": False, "generated": show is not None,
               "style": show.track.get("style") if show else None, "section": None}
        if show is not None and self.transport.playing:
            bar = show.grid.bar_at(self._position(now))
            out["section"] = next((s["kind"] for s in show.track.get("sections", [])
                                   if s["start_bar"] <= bar < s["end_bar"]), None)
        return out

    def _preview_bar(self, seconds: float, now: float) -> float:
        # On the music's beat while the track plays, else on our own clock in the show's tempo.
        if self.transport.playing:
            return self._grid().bar_at(seconds)
        return 1.0 + (now - self.preview_t0) / self.show.grid.seconds_per_bar

    def _looks_bar(self, seconds: float, now: float) -> float:
        if self.transport.playing:
            return self._grid().bar_at(seconds)
        return 1.0 + (now - self.clock_t0) / self.show.grid.seconds_per_bar

    def set_backdrop(self, on: bool) -> None:
        with self.lock:
            self.backdrop = bool(on)

    def _backdrop_frame(self) -> dict:
        """Plain light to see the looks on: pars and heads at 60 % white, heads on the crowd."""
        frame = {key: FixtureState() for key in self.rig.fixtures}
        centre = (*self.rig.crowd_center(), 0.0)
        for key, fixture in self.rig.fixtures.items():
            if fixture.kind in ("par", "par_uv", "head"):
                frame[key].intensity = 0.6
                if fixture.kind == "head":
                    frame[key].target = centre
        return frame

    def event(self, now: float, sim: bytes | None) -> str:
        with self.lock:
            seconds = self._position(now)
            status = self.op.status(now) | {"quiet": self.quiet is not None}
            said = self._pad_said
            pads = {"down": sorted(self.pads_down), "note": said[0] if said and 0 <= now - said[1] < 3 else None}
            playing = self.transport.playing
            note = self.follower.note() if self.follower else None
            if self._silent:
                note = "VirtualDJ zamilkł. " + ("Grają autoloopy w ostatnim tempie." if self.autoloops.on else "Pokaz leci dalej w ostatnim tempie.")
            if note is None and self.follower is not None and self.follower.path:
                broken = self.track_errors.get(self.canonical(self.follower.path))
                if broken:
                    note = f"{broken} — grają autoloopy."

            preview = self.preview
            preview_bar = self._preview_bar(seconds, now) if preview else None
            looks = self.looks.status(now)
            looks_bar = self._looks_bar(seconds, now)
            backdrop = self.backdrop
            autoloop = self.autoloops.status(looks_bar)
            autoloop["by_you"] = autoloop["on"] and not self.loops_by_itself and not self._rescue
            track = self._track(now)
            bar = self.show.grid.bar_at(seconds)
            visual_show, visual_bar = self.show if track is None else None, looks_bar
            desk, on_air, mixing = None, self.vdj_on_air(), self._mixing()
            if self.desk_active(now):
                # The editor's player drives the lights: its track, time and bar (Występ says so).
                seconds, playing = self.desk.position(now), self.desk.playing
                name = Path(self.desk_path.replace("\\", "/")).name
                try:
                    visual_show = self.editor().show(self.desk_path)
                    grid = visual_show.grid
                except Exception:
                    grid = self.show.grid
                bar = looks_bar = grid.bar_at(seconds)
                visual_bar = bar
                track = {"name": name, "bpm": round(grid.bpm, 2), "grid": True, "show": True, "desk": True}
                desk = {"name": name, "path": self.desk_path, "t": round(seconds, 3), "playing": playing}
            rhythm = self.rhythm_status()
            audience_path, other_path = None, None
            audience_grid = self.show.grid
            length = None
            if desk:
                audience_path, audience_grid = self.desk_path, grid
            elif self.follower is not None and self.follower.path:
                path = self.follower.path
                audience_path = path
                visual_show = self.show if self.follower.on_show_track() else self._ready_show(path)
                audience_grid = visual_show.grid if visual_show is not None else self._grid()
                if mixing:
                    other_path = next((d["name"] for d in mixing["decks"] if not d["lead"] and d["share"] >= 0.13), None)
            elif self.follower is None:
                audience_path = self.show.track.get("path")
            if audience_path:
                from .vdj_db import find
                audience_row = find(self.tracks, audience_path)
                if audience_row is not None:
                    length, audience_path = audience_row.length_s, audience_row.path or audience_path
            if not length and visual_show is not None:
                length = visual_show.track.get("length_s")
            stage_bpm = (self.follower.bpm() if self.follower is not None and not desk else None) or audience_grid.bpm
            section, audience = audience_info(visual_show, audience_grid, seconds, stage_bpm, length, audience_path, playing, other_path)
            if audience_path:
                wave = self._audience_wave
                if wave is None or wave[1] != audience_path:
                    wave = (secrets.token_urlsafe(12), audience_path, audience_grid, length)
                    self._audience_wave = wave
                elif wave[2:] != (audience_grid, length):
                    self._audience_wave = (wave[0], audience_path, audience_grid, length)
                audience |= {"wave_id": wave[0], "position_s": round(seconds, 3),
                             "rate": stage_bpm / audience_grid.bpm if audience_grid.bpm > 0 else 1}
            else:
                self._audience_wave = None
            bpm = stage_bpm
            sound_show = visual_show
            accent_path = audience_path
            accent_deck = self.follower.lead if self.follower is not None and not desk else None
            stage_ahead, _ = self._ahead(playing)
            manual_bar = visual_bar + stage_ahead * stage_bpm / 240
            visual_bar = manual_bar
            if not desk and self.follower is not None:
                leader = self.follower.feed.decks.get(rhythm["deck"])
                if leader is not None:
                    bpm = leader.bpm or bpm
                    position = self.follower.clocks[rhythm["deck"]].position(now, leader.playing)
                    if self.follower.bar_of and position is not None and leader.path:
                        detected = self.follower.bar_of(leader.path, position)
                        if detected is not None:
                            visual_bar = detected + stage_ahead * bpm / 240
                            accent_deck = rhythm["deck"]
                            accent_path = leader.path
                            if rhythm["deck"] != self.follower.lead:
                                sound_show = self._ready_show(leader.path)
            source = (accent_path, accent_deck, audience_path)
            if source != self._visual_source:
                self._visual_source = source
                self._visual_source_id += 1
            from .visual_cues import accents
            shown_accents = (accents(sound_show, visual_bar, bpm,
                                     manual=(visual_show, manual_bar, stage_bpm))
                             if playing and not self._silent and (sound_show is not None or visual_show is not None)
                             and not (self._visual_dark or self._visual_only) else [])
            visual = {"section": section["kind"] if section else None, "bar": round(visual_bar, 3), "playing": playing,
                      "start_bar": section["start_bar"] if section else None,
                      "section_bar": round(manual_bar, 3),
                      "bars_per_second": max(0.0, bpm / 240), "colors": self._visual_colors,
                      "hits": 0.0 if self._visual_only else self._visual_hit, "laser_only": self._visual_only,
                      "audience": audience, "accents": shown_accents, "accent_source": str(self._visual_source_id),
                      "accent_gains": {kind: round(gain, 3) for kind, gain in self._accent_gains.get(accent_deck, {}).items()},
                      "stage_dark": self._visual_dark,
                      "analysis": self.analysis_progress.get(self.canonical(audience_path)) if audience_path else None,
                      "control": self._visual_controls.status() if self._visual_controls is not None else
                      {"hold": False, "black": False, "step": 0, "revision": 0}}
        body = {"track": track, "t": round(seconds, 3), "bar": round(bar, 3), "desk": desk, "vdj_on_air": on_air, "mixing": mixing, "pads": pads,
                "lines": self.lines(), "silent": self._silent, "playing": playing, "status": status, "note": note, "preview": preview,
                "preview_bar": round(preview_bar, 3) if preview_bar is not None else None,
                "looks": looks, "looks_bar": round(looks_bar, 3), "backdrop": backdrop, "autoloop": autoloop,
                "rhythm": rhythm, "visual": visual}
        if sim is not None:
            body["dmx"] = base64.b64encode(sim).decode()
            if self.home.lamps:
                body["home"] = self.home.bytes(self.home_shown())
            if self.smoke is not None:
                body["haze"] = round(self.smoke.level, 3)
        return json.dumps(body)

    def start(self, lamps=None, on_fatal=None) -> None:
        self.running = True
        self.thread = threading.Thread(target=self._run, args=(lamps, on_fatal), daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.running = False
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=2)
        if self._preview_window is not None:
            self._preview_window.close()

    def _run(self, lamps, on_fatal) -> None:
        interval = 1.0 / FPS
        next_tick = self.clock()
        tick = 0
        previous_dark = (False, False)
        try:
            while self.running:
                now = self.clock()
                sim, lamp_frame = self.frames(now)
                if lamps is not None:
                    lamps.send(lamp_frame, now)
                listeners = list(self.subscribers.items())
                full = self.event(now, sim) if any(not light for _, light in listeners) else None
                darkness = (self._visual_only, self._visual_dark)
                status_due = tick % 4 == 0 or previous_dark != darkness
                light = self.event(now, None) if status_due and any(light for _, light in listeners) else None
                previous_dark = darkness
                for q, status_only in listeners:
                    message = light if status_only else full
                    if message is None:
                        continue
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                    q.put_nowait(message)
                tick += 1
                next_tick = max(next_tick + interval, self.clock())     # a late frame is not made up for by a burst
                time.sleep(max(0.0, next_tick - self.clock()))
        except Exception as error:  # noqa: BLE001 — any failure must end in darkness, not a frozen frame
            self.error = f"{type(error).__name__}: {error}"
            self.running = False
            if lamps is not None:
                try:
                    lamps.send(bytes(512))
                except Exception:  # noqa: BLE001
                    pass
            if on_fatal:
                on_fatal(self.error)

    # ---- access ----
    def login(self, code: str, now: float, ip: str = "?") -> str | None:
        with self.lock:
            if now < self.locked_until.get(ip, 0.0):
                return None
            if not secrets.compare_digest(str(code).encode("utf-8"), self.code.encode("utf-8")):
                failed = [t for t in self.failed.get(ip, []) if now - t < LOCKOUT_S] + [now]
                self.failed[ip] = failed
                if len(failed) >= MAX_FAILED_LOGINS:
                    self.locked_until[ip], self.failed[ip] = now + LOCKOUT_S, []
                return None
            token = secrets.token_urlsafe(24)
            self.tokens.add(token)
            return token

    def authorized(self, client_ip: str, cookie_header: str | None) -> bool:
        if client_ip in self.local_addresses:
            return True
        for part in (cookie_header or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == TOKEN_COOKIE and value in self.tokens:
                return True
        return False


class Rejected(Exception):
    def __init__(self, status: int, error: str):
        super().__init__(error)
        self.status, self.error = status, error


class LiveHandler(Handler):
    live: Live

    def _json(self, status: int, body: dict, cookie: str | None = None) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if self.path.startswith("/editor/playlist-review/"):
            self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", f"{TOKEN_COOKIE}={cookie}; HttpOnly; SameSite=Strict; Path=/")
        try:
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # The editor cancels an outstanding preview frame when it switches track or window.
            pass

    def _ip(self) -> str:
        return self.client_address[0]

    def _local(self) -> bool:
        return self._ip() in self.live.local_addresses

    def _ok(self) -> bool:
        return self.live.authorized(self._ip(), self.headers.get("Cookie"))

    def _host_ok(self) -> bool:
        """Only IP addresses or localhost as Host: a web page under another name
        (DNS rebinding) cannot talk to us."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host == "localhost" or _is_ip(host)

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return urlsplit(origin).netloc.lower() == (self.headers.get("Host") or "").lower()

    def _is_show_data(self) -> bool:
        target = Path(self.translate_path(self.path)).resolve()
        data = (SIM / "data").resolve()
        return target == data or data in target.parents

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json(403, {"ok": False, "error": "nieznany adres"})
        path = self.path.split("?", 1)[0]
        live = self.live
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/live.html" if self._local() else "/panel.html")
            return self.end_headers()
        if path == "/live/info":
            info = {**show_meta(live.show, live.rig), "fog_verified": bool(live.cal.get("fog", {}).get("verified")), "allow": live.rig.allow,
                    "lasers_approved": sorted({e["laser"] for e in live.cal["lasers"]["approved"] if e.get("laser")}),
                    "palettes": PALETTES, "head_targets": list(HEAD_TARGETS),
                    "lan": self.server.server_address[0] == "0.0.0.0", "source": live.source,
                    "panel_urls": [f"http://{ip}:{self.server.server_address[1]}/panel.html" for ip in lan_ips()]}
            if self._local():
                info["code"] = live.code
            info.pop("audio_path", None)
            return self._json(200, info)
        if path == "/autoloops/bank":
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            return self._json(200, {"banks": live.autoloops.bank})
        if path == "/looks/bank":
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            return self._json(200, {"banks": live.looks.bank})
        if path == "/editor/audio":
            # The editor plays the track itself; only files that are in VirtualDJ's databases, only here.
            if not self._local():
                return self._json(403, {"ok": False, "error": "tylko z tego komputera"})
            given = parse_qs(self.path.partition("?")[2]).get("path", [""])[0]
            file = self._library_file(given)
            if file is None:
                return self._json(404, {"ok": False, "error": "tego pliku nie ma w bazie VirtualDJ"})
            return self._send_file(file, AUDIO_TYPES.get(file.suffix.lower(), "application/octet-stream"))
        if path == "/editor/demo-audio":
            if not self._local():
                return self._json(403, {"ok": False, "error": "tylko z tego komputera"})
            return self._send_file(EDITOR_DEMO, "audio/wav")
        if path.startswith("/editor/"):
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            try:
                return self._json(200, self._editor_get(path, self.path.partition("?")[2]))
            except Rejected as error:
                return self._json(error.status, {"ok": False, "error": error.error})
        if path == "/live/mix":
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            with live.lock:
                mix = dict(live.mix)
            return self._json(200, {"mix": mix})
        if path == "/pult":
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            return self._json(200, {"buttons": live.buttons_now(live.clock()), "pads": live.pads})
        if path == "/live/lead":
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            return self._json(200, {"lead": live.lead, "max": LEAD_MAX_MS})
        if path == "/live/lines":
            return self._json(200, {"lamps": live.lamp_line is not None, "lines": live.lines()})
        if path == "/live/rig.json":
            return self._json(200, rig_json(live.rig, live.sim_cal) | {"home": live.home.lamps})
        if path == "/live/preview/window":
            if not self._local():
                return self._json(403, {"ok": False, "error": "tylko z tego komputera"})
            token = parse_qs(self.path.partition("?")[2]).get("id", [None])[0]
            return self._json(200, live.preview_window().status(token))
        if path == "/live/audience/wave":
            if not self._ok():
                return self._json(403, {"ok": False})
            token = parse_qs(self.path.partition("?")[2]).get("id", [None])[0]
            with live.lock:
                wave = live._audience_wave
                job = live.audio_jobs.get(live.canonical(wave[1])) if wave is not None and token == wave[0] else None
            if wave is None or token != wave[0]:
                return self._json(404, {"ok": False})
            from .audience import stored_wave
            picture = stored_wave(live.analysis_dir, *wave[1:])
            if picture is not None:
                return self._json(200, picture)
            if job is not None and job.is_alive():
                self.send_response(204)
                return self.end_headers()
            return self._json(404, {"ok": False})
        if path == "/live/stream":
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            return self._stream(status_only="status=1" in self.path.partition("?")[2])
        if path.lower().startswith("/data") or self._is_show_data():
            return self.send_error(404)
        return super().do_GET()

    def _library_file(self, given: str) -> Path | None:
        """The file of a track known to VirtualDJ's databases (exact path, any case), else None."""
        from .vdj_db import _norm
        live, key = self.live, _norm(given or "")
        if not key:
            return None
        with live.lock:
            track = live.tracks.get(key)
            found = track.path if track is not None and track.path else None
            if found is None and track is None:
                found = next((r["path"] for r in (live._library or []) if _norm(r["path"]) == key), None)
        if found is None and track is not None:
            found = given
        return Path(found) if found and Path(found).is_file() else None

    def _stream(self, status_only: bool) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q: queue.Queue = queue.Queue(maxsize=1)
        self.live.subscribers[q] = status_only
        try:
            while self.live.running:
                try:
                    message = q.get(timeout=1.0)
                except queue.Empty:
                    continue
                self.wfile.write(f"data: {message}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            self.live.subscribers.pop(q, None)

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Rejected(400, "zła długość")
        if length < 0:
            raise Rejected(400, "zła długość")
        if length > (EDITOR_BODY_MAX if self.path.startswith("/editor/") else BODY_MAX):
            raise Rejected(413, "za duże na jeden raz")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise Rejected(400, "zły JSON")
        if not isinstance(body, dict):
            raise Rejected(400, "zły JSON")
        return body

    def do_POST(self) -> None:
        try:
            if not self._host_ok() or not self._origin_ok():
                raise Rejected(403, "obca strona")
            status, body, cookie = self._post(self.path.split("?", 1)[0], self._body())
        except Rejected as rejected:
            self._json(rejected.status, {"ok": False, "error": rejected.error})
            return self._linger()
        self._json(status, body, cookie)            # written outside live.lock

    def _linger(self) -> None:
        """A request refused before it was read to its end: take the rest in for a moment. Closed with unread data,
        Windows aborts the connection and the reason for the refusal never arrives."""
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(0.25)
            end = time.monotonic() + 2
            while time.monotonic() < end and self.connection.recv(1 << 16):
                pass
        except OSError:
            pass

    def _post(self, path: str, body: dict) -> tuple[int, dict, str | None]:
        live = self.live
        now = live.clock()
        if path == "/panel/login":
            token = live.login(str(body.get("code", "")), now, self._ip())
            if token is None:
                raise Rejected(403, "zły kod albo chwilowa blokada")
            return 200, {"ok": True}, token
        if path == "/live/transport":
            if not self._local():
                raise Rejected(403, "tylko z tego komputera")
            if live.source != "player":
                raise Rejected(409, "pozycję utworu podaje VirtualDJ")
            t = body.get("t", 0.0)
            if not isinstance(t, (int, float)) or not math.isfinite(t):
                raise Rejected(400, "zła pozycja")
            with live.lock:
                live.transport.set(float(t), bool(body.get("playing")), now)
            return 200, {"ok": True}, None
        if path in ("/live/preview/open", "/live/preview/top", "/live/preview/visual", "/live/rhythm"):
            if not (self._local() if path in ("/live/preview/open", "/live/preview/top") else self._ok()):
                raise Rejected(403, "brak dostępu")
            try:
                if path == "/live/rhythm":
                    reply = {"rhythm": live.set_rhythm(body)}
                elif path == "/live/preview/visual":
                    reply = {"control": live.visual_controls().action(body.get("action"))}
                elif path == "/live/preview/open":
                    mode = body.get("mode")
                    if mode not in ("3d", "plan", "tv", "off"):
                        raise ValueError("nieznany tryb podglądu")
                    dj = body.get("dj", True)
                    if type(dj) is not bool:
                        raise ValueError("wybierz jakość podglądu")
                    reply = live.preview_window().open(self.server.server_address[1], mode, dj, token=body.get("id"))
                else:
                    reply = live.preview_window().pin(body.get("id"), body.get("on"))
            except (ValueError, OSError) as error:
                raise Rejected(400, str(error))
            return 200, {"ok": True} | reply, None
        if path.startswith("/autoloops/"):
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            return self._autoloops_post(path[len("/autoloops/"):], body)
        if path.startswith("/looks/") or path == "/bank/backdrop":
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            return self._looks_post(path, body, now)
        if path == "/editor/transport":
            # Where the editor's player is (it plays the track itself). Only from this computer.
            if not self._local():
                raise Rejected(403, "tylko z tego komputera")
            if body.get("release"):
                live.set_desk(None, now=now)
                return 200, {"ok": True}, None
            t = body.get("t")
            if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) or t < 0:
                raise Rejected(400, "zła pozycja")
            from .vdj_db import _norm
            if _norm(str(body.get("path") or "")) not in live.tracks:
                raise Rejected(404, "tego utworu nie ma w bazie VirtualDJ (z siatką beatów)")
            live.set_desk(str(body["path"]), float(t), bool(body.get("playing")), now, touch=bool(body.get("touch")))
            return 200, {"ok": True}, None
        if path == "/editor/audition":
            # A key shown on the stage while you look for it; nothing is recorded. Only from this computer.
            if not self._local():
                raise Rejected(403, "tylko z tego komputera")
            if body.get("clear"):
                live.clear_audition()
                return 200, {"ok": True}, None
            try:
                if "fade" in body:
                    live.audition_fade(str(body.get("path") or ""), str(body["fade"]), body.get("level"), now)
                    return 200, {"ok": True}, None
                live.audition_key(str(body.get("path") or ""), str(body.get("key") or ""), bool(body.get("down")), now)
            except KeyError:
                raise Rejected(400, "ten klawisz nic nie robi")
            except (LookupError, ValueError) as error:   # ValueError: EditorError, e.g. no beat grid
                raise Rejected(409, str(error))
            return 200, {"ok": True}, None
        if path == "/editor/library/music":
            if not self._local():
                raise Rejected(403, "folder muzyki można dodać tylko z tego komputera")
            if self.headers.get_content_type() != "application/json":
                raise Rejected(415, "oczekiwano JSON")
            return 200, self._add_music_folder(body), None
        if path == "/editor/playlist-review/start":
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            from .vdj_library import read_list
            name = body.get("name")
            if live.vdj_docs is None or not isinstance(name, str) or not name:
                raise Rejected(400, "wybierz playlistę VirtualDJ")
            try:
                paths = read_list(Path(live.vdj_docs) / "Playlists", name)
                live.refresh_tracks()
                return 200, live.playlist_review.start(name, paths, live.library(), style=live.style, publish_lock=live.lock), None
            except ValueError as error:
                raise Rejected(400, str(error))
            except OSError as error:
                raise Rejected(409, f"nie udało się odczytać playlisty ({error})")
        if path == "/editor/playlist-review/skip":
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            name, track = body.get("name"), body.get("path")
            if not isinstance(name, str) or not isinstance(track, str):
                raise Rejected(400, "wybierz utwór z przeglądu playlisty")
            try:
                return 200, live.playlist_review.skip(name, live.canonical(track)), None
            except ValueError as error:
                raise Rejected(409, str(error))
        if path.startswith("/editor/"):
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            return 200, self._editor_post(path[len("/editor/"):], body, now), None
        if path in ("/pult", "/pult/pad"):
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            try:
                if path == "/pult/pad":
                    live.set_pad(body.get("pad"), body.get("button"), str(body.get("way") or "hold"))
                    return 200, {"ok": True, "pads": live.pads}, None
                on, reason = live.pult(str(body.get("id")), str(body.get("do")), now)
            except ValueError as error:
                raise Rejected(400, str(error))
            return 200, {"ok": reason is None, "on": on} | ({"reason": reason} if reason else {}), None
        if path == "/live/lead":
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            try:
                live.set_lead(body)
            except ValueError as error:
                raise Rejected(400, str(error))
            return 200, {"ok": True, "lead": live.lead}, None
        if path == "/live/mix":
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            from .mixer import DEFAULT as MIX_DEFAULT, check
            try:
                changes = {} if body.get("reset") else check({k: v for k, v in body.items() if k != "reset"})
            except ValueError as error:
                raise Rejected(400, str(error))
            with live.lock:
                live.mix = dict(MIX_DEFAULT) if body.get("reset") else live.mix | changes   # reset: back in step gently
                return 200, {"ok": True, "mix": dict(live.mix)}, None
        if path == "/bank/preview":
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            try:
                live.set_preview(None if body.get("off") else body, now)
            except (ValueError, TypeError, KeyError) as error:
                raise Rejected(400, str(error))
            return 200, {"ok": True}, None
        if not path.startswith("/panel/"):
            raise Rejected(404, "nie ma")
        if not self._ok():
            raise Rejected(403, "brak dostępu — podaj kod")
        action = path[len("/panel/"):]
        if action == "let-go":
            live.let_go_of_everything(now)
            return 200, {"ok": True}, None
        if action == "quiet":
            try:
                live.quiet_until_drop(bool(body.get("on")), now)
            except ValueError as error:
                return 200, {"ok": False, "reason": str(error)}, None
            return 200, {"ok": True}, None
        try:
            with live.lock:
                if action == "press":
                    reason = live.op.press(str(body.get("name")), now, latch=bool(body.get("latch")))
                    return 200, {"ok": reason is None, "reason": reason}, None
                if action == "keepalive":
                    live.op.keepalive(str(body.get("name")), now)
                elif action == "release":
                    live.op.release(str(body.get("name")), now)
                elif action == "set":
                    live.op.set(**{k: body[k] for k in ("palette", "uv", "heads", "master") if k in body})
                elif action == "mute":
                    live.op.mute(str(body.get("group")), bool(body.get("on")))
                elif action == "reset":
                    live.op.reset()
                else:
                    raise Rejected(404, "nie ma")
        except (ValueError, TypeError) as error:
            raise Rejected(400, str(error))
        return 200, {"ok": True}, None


    # ---- editor (edytor.html)
    def _editor_path(self, given) -> str:
        live = self.live
        if given:
            return live.canonical(str(given))
        playing = live.follower.path if live.follower is not None else None
        if playing:
            return live.canonical(playing)
        if live.follower is None:
            return live.show.track["path"]
        raise Rejected(409, "w VirtualDJ nic nie gra — wybierz utwór z listy")

    def _editor_get(self, path: str, query: str) -> dict:
        from urllib.parse import parse_qs
        from .editor import EditorError
        live, args = self.live, {k: v[0] for k, v in parse_qs(query).items()}
        if path == "/editor/library":                 # read outside the lights' lock: it takes up to a second
            return self._editor_library()
        if path == "/editor/playlist-review/status":
            return live.playlist_review.status()
        if path == "/editor/rezyseria/frame":
            selected, token, which = (args.get(key) for key in ("path", "token", "which"))
            if not selected or not token or which not in ("before", "after"):
                raise Rejected(400, "wybierz utwór i wersję do podglądu")
            try:
                bar = float(args.get("bar", ""))
                return live.editor().director_preview(live.canonical(selected), token, which, bar)
            except (OSError, ValueError) as error:
                raise Rejected(409, str(error))
        if path == "/editor/playlist-review/frame":
            version, selected = args.get("version"), args.get("path")
            if not selected or not version:
                raise Rejected(400, "wybierz utwór i wersję do podglądu")
            try:
                bar = float(args.get("bar", ""))
            except ValueError:
                raise Rejected(400, "zły takt") from None
            try:
                return live.playlist_review_frame(selected, version, bar)
            except (OSError, ValueError) as error:
                raise Rejected(409, str(error))
        if path in ("/editor/wave", "/editor/wave/status"):
            from .waveform import load_or_read_wave
            file = self._library_file(args.get("path", ""))
            if file is None:
                raise Rejected(404, "tego pliku nie ma w bazie VirtualDJ")
            key = live.canonical(str(file))
            if path.endswith("/status"):
                return {"analysis": live.wave_progress.get(key, {"phase": "queued", "completed": None, "total": None})}
            with live.wave_lock:
                def progress(step, completed, total):
                    live.wave_progress[key] = {"phase": "waveform", "step": step, "completed": completed, "total": total}
                try:
                    picture = load_or_read_wave(live.analysis_dir, str(file), progress)
                finally:
                    live.wave_progress.pop(key, None)
                return {"wave": picture}
        if path == "/editor/library/list" and live._library is None:
            self._editor_library()
        with live.lock:
            if path == "/editor/tracks":
                q = args.get("q", "").lower()
                names = [k for k in live.tracks if q in k][:60]
                return {"tracks": [{"path": live.tracks[k].path or k,
                                    "name": Path((live.tracks[k].path or k).replace("\\", "/")).name,
                                    "bpm": round(live.tracks[k].grid.bpm, 1),
                                    "breaks": len(live.tracks[k].breaks)} for k in names],
                        "playing": live.follower.path if live.follower is not None else None}
            if path == "/editor/library/list":
                from .vdj_library import read_list
                folder = {"playlist": "Playlists", "history": "History"}.get(args.get("kind", ""))
                if folder is None or live.vdj_docs is None:
                    raise Rejected(400, "nieznana lista")
                try:
                    paths = read_list(Path(live.vdj_docs) / folder, args.get("name", ""))
                except ValueError as error:
                    raise Rejected(400, str(error))
                known = {r["path"].replace("/", "\\").strip().lower() for r in live._library} | set(live.tracks)
                return {"paths": paths, "missing": [p for p in paths if p.replace("/", "\\").strip().lower() not in known]}
            if path == "/editor/presets":
                from . import presets
                return presets.listing()
            if path == "/editor/rezyseria/templates":
                try:
                    return live.editor().transition_templates()
                except (EditorError, OSError) as error:
                    raise Rejected(500, str(error))
            if path == "/editor/changes":
                return {"changes": live.editor().changes()}
            if path == "/editor/state":
                try:
                    state = live.editor().state(self._editor_path(args.get("path")))
                except EditorError as error:
                    raise Rejected(404, str(error))
                f = live.follower
                state["playing_here"] = bool(f is not None and f.path and _same_track(f.path, state["path"]))
                state["desk_here"] = bool(live.desk_active(live.clock()) and _same_track(live.desk_path, state["path"]))
                state["vdj_on_air"], state["vdj"] = live.vdj_on_air(), live.follower is not None
                try:
                    state["proposal"] = live.library().proposal(state["path"])
                except ValueError:
                    state["proposal"] = None
                live.editor().seen[state["path"]] = (state["proposal"] or {}).get("version")
                state["previewing"] = bool(live.proposal_preview and _same_track(live.proposal_preview, state["path"]))
                state["bar_now"] = round(live._looks_bar(live.transport.position(live.clock()), live.clock()), 3)
                if state.get("energy") is None or not state["heard"]:
                    live.read_audio(state["path"])
                    busy = state["path"] in live.audio_jobs and live.audio_jobs[state["path"]].is_alive()
                    state["heard_pending"] = busy and not state["heard"]
                    if state.get("energy") is None:
                        state["energy_pending"] = busy
                state["analysis"] = live.analysis_progress.get(live.canonical(state["path"]), {
                    "phase": "ready" if state.get("energy") and state["heard"] else "unavailable",
                    "completed": None, "total": None,
                })
                return state
            if path == "/editor/inspect":
                from .inspect_frame import inspect_frame
                selected = self._editor_path(args.get("path"))
                try:
                    show = live.track_shows.get(selected)
                    if show is None:
                        show = live.show if _same_track(live.show.track["path"], selected) else live.library().current_show(selected)
                except (ValueError, KeyError) as error:
                    raise Rejected(404, str(error))
                try:
                    return inspect_frame(show, live.rig, float(args.get("bar", "")), args.get("key"), args.get("hide"))
                except (ValueError, OverflowError) as error:
                    raise Rejected(400, str(error))
            if path == "/editor/frame":
                # A still of the track's show at a bar, for the editor's stage while VirtualDJ doesn't play it.
                # Simulator values only: nothing here reaches the lamps.
                try:
                    bar = float(args.get("bar", ""))
                except ValueError:
                    raise Rejected(400, "zły takt")
                if not math.isfinite(bar) or bar < 1:
                    raise Rejected(400, "zły takt")
                try:
                    show = live.editor().show(self._editor_path(args.get("path")))
                except EditorError as error:
                    raise Rejected(404, str(error))
                frame = render(show, live.rig, show.grid.seconds_at(bar))
                return {"bar": bar, "dmx": base64.b64encode(to_dmx(frame, live.rig, live.sim_cal)).decode(),
                        **live.preview_ambient(frame, live.home_show.shine(show, bar))}
        raise Rejected(404, "nie ma")

    def _editor_library(self) -> dict:
        """Every VirtualDJ track with its tags, plays and show status, plus the playlists and history days.
        Read again at most every 30 s (play counts change while you play), never under live.lock: reading both
        databases takes up to a second and the lights must not wait. A database caught while VirtualDJ writes
        it keeps the last good library."""
        from . import vdj_library
        live, now = self.live, self.live.clock()
        live.refresh_tracks()                          # what the window shows can also be opened
        with live.library_lock:
            revision = live._music_revision
            if live._library is None or now - live._library_at > 30.0 or revision != live._library_music_revision:
                try:
                    rows = vdj_library.load_library(live.library_dbs)
                except Exception as error:             # half-written XML and the like
                    if live._library is None:
                        raise Rejected(503, f"bazy VirtualDJ nie da się teraz przeczytać ({error}); spróbuj za chwilę")
                else:
                    if live.dbs_away and live._library:    # the disk went away: its tracks stay on the list
                        known = {r["path"].lower() for r in rows}
                        rows += [r for r in live._library if r["path"].lower() not in known]
                    gone = vdj_library.gone()
                    live._library = [r | vdj_library.show_info(r["path"], live.shows_dir, r["has_grid"])
                                    | {"gone": gone(r["path"])} for r in rows]
                    live._library_music_revision = revision
                live._library_at = now
            tracks = live._library
            music = live.music.status() if self._local() and live.music else None
            if music is not None and revision != live._music_revision:
                # The last track can become ready during the library read. Keep the editor polling until it sees it.
                music["scanning"] = True
        docs = Path(live.vdj_docs) if live.vdj_docs else None
        return {"tracks": tracks, "music": music, "away": [str(db) for db in live.dbs_away],
                "sessions": vdj_library.last_sessions(docs / "History") if docs else [],
                "playlists": vdj_library.list_names(docs / "Playlists") if docs else [],
                "history": vdj_library.list_names(docs / "History", newest_first=True) if docs else []}

    def _add_music_folder(self, body: dict) -> dict:
        from . import folder_picker, settings
        from .own_music import OwnMusic

        try:
            given = folder_picker.pick() if body.get("pick") is True else body.get("folder")
            if given == "" and body.get("pick") is True:
                return {"ok": True, "cancelled": True}
            if not isinstance(given, str) or not given.strip() or "\0" in given:
                raise ValueError("Wpisz pełną ścieżkę folderu, np. D:\\Muzyka.")
            folder = Path(given.strip().strip('"'))
            if not folder.is_absolute():
                raise ValueError("Wpisz pełną ścieżkę folderu, np. D:\\Muzyka.")
            # Keep drive letters (including mapped drives) and aliases as entered in VirtualDJ.
            folder = Path(os.path.normpath(folder))
            if not stat.S_ISDIR(folder.stat().st_mode):
                raise ValueError("To jest plik. Wybierz folder z muzyką.")
            with os.scandir(folder) as entries:
                next(entries, None)
            added = settings.add_music_folder(folder)
        except FileNotFoundError:
            raise Rejected(404, "Nie ma tego folderu. Sprawdź ścieżkę i czy dysk jest podłączony.") from None
        except PermissionError:
            raise Rejected(403, "Brak dostępu do folderu lub pliku ustawień.") from None
        except (ValueError, RuntimeError) as error:
            raise Rejected(400, str(error)) from None
        except (OSError, settings.SettingsError) as error:
            raise Rejected(409, f"Nie udało się dodać folderu ({error}).") from None

        live = self.live
        with live.library_lock, live.lock:
            if live.music is None:
                live.music = OwnMusic(OUT, [folder], live.take_music)
                live.library_dbs.append(live.music.database)
                live._take_music()
                live.music.start(live.from_vdj)
            else:
                live.music.add_folder(folder)
        return {"ok": True, "folder": str(folder), "added": added}

    def _editor_post(self, action: str, body: dict, now: float) -> dict:
        from .analysis import Section
        from .editor import EditorError, not_saved
        live = self.live
        try:
            with live.lock:
                ed, path = live.editor(), self._editor_path(body.get("path"))
                if action in ("rec", "stop"):
                    f = live.follower
                    latency = float(body.get("latency_ms", 0)) / 1000
                    if not math.isfinite(latency):
                        raise Rejected(400, "zły czas nagrania")
                    grid = ed.show(path).grid
                    # Stop also when Edycja stood paused so long that it gave the lights back: it recorded, it knows where.
                    paused = action == "stop" and live._desk_fresh(now) and not live.vdj_on_air()
                    if (live.desk_active(now) or paused) and _same_track(live.desk_path, path):
                        # The editor's player: record where it plays; on pause keys only light, never record.
                        captured = body.get("media") if action == "rec" else None
                        if captured is not None and (isinstance(captured, bool) or not isinstance(captured, (int, float))
                                                     or not math.isfinite(captured) or captured < 0):
                            raise Rejected(400, "zły czas naciśnięcia")
                        if action == "rec" and body.get("down", True) and not live.desk.playing:
                            if captured is None or captured > live.desk.position(now):
                                raise Rejected(409, "pauza: klawisze tylko podglądasz, nagrywa się przy graniu")
                        bar = grid.bar_at((live.desk.position(now) if captured is None else captured) - latency)
                    else:
                        if f is not None and not (f.path and _same_track(f.path, path)):
                            if action == "stop" and not any(_same_track(k[0], path) for k in ed.open):
                                return {"ok": True}       # ended already, when VirtualDJ changed the track
                            print(f"Edycja: VirtualDJ podaje utwór {f.path!r}, w edytorze jest {path!r}", flush=True)
                            raise Rejected(409, "w VirtualDJ gra inny utwór niż ten w edytorze")
                        if action == "rec" and body.get("down", True) and not live.transport.playing:
                            raise Rejected(409, "pauza w VirtualDJ: klawisze tylko podglądasz, nagrywa się przy graniu")
                        if action == "rec" and body.get("down", True) and now - live.transport.anchor_t > SIGNAL_LOST_S:
                            # MIDI went quiet while the music plays: where the music really is, nobody knows.
                            live._end_open_blocks(path, live.transport.anchor_s)
                            raise Rejected(409, "brak sygnału z VirtualDJ (MIDI): nagrywanie wstrzymane, "
                                                "otwarty blok skończył się tam, gdzie był ostatni sygnał")
                        bar = grid.bar_at(live.transport.position(now) - latency)
                    if action == "rec" and body.get("down", True) and bar < 1:
                        raise Rejected(409, "przed pierwszym taktem nic się nie nagrywa: klawisze tylko podglądasz")
                    if action == "stop":
                        ed.stop(path, bar)
                    else:
                        punch = body.get("punch")
                        ed.press(path, str(body.get("key", "")), bar, bool(body.get("down", True)),
                                 str(body.get("lane", "")), str(body.get("mode", "overdub")),
                                 [float(punch[0]), float(punch[1])] if punch else None,
                                 float(body.get("quantize", 0) or 0), take=body.get("take"))
                elif action == "lanes":
                    ed.set_lanes(path, body.get("lanes") or {}, body.get("auto_mute"))
                elif action == "grid":
                    try:
                        live.fix_grid(path, str(body.get("fix", "")))
                    except (ValueError, OSError) as error:
                        raise EditorError(str(error))
                elif action == "contrast":
                    ed.set_contrast(path, body.get("value"), hold=body.get("hold") is True)
                elif action == "sense":
                    ed.set_sense(path, body.get("value"), hold=body.get("hold") is True)
                elif action == "undo":
                    ed.undo(path, take=body.get("take") is True)
                elif action == "keep":
                    ed.keep(path)
                elif action == "discard":
                    ed.discard(path)
                elif action == "redo":
                    ed.redo(path)
                elif action == "item/delete":
                    ed.delete_item(path, body.get("id"))
                elif action == "item/move":
                    ed.move_item(path, body.get("id"), float(body["start"]), float(body["end"]))
                elif action == "items/copy":
                    count = ed.copy_items(path, body.get("ids"), body.get("anchor"))
                    if body.get("cut") is True:       # Ctrl+X: the same blocks, before anything else can change
                        ed.delete_items(path, body.get("ids"))
                    return {"ok": True, "count": count}
                elif action == "items/paste":
                    return {"ok": True} | ed.paste_items(path, body.get("at"))
                elif action == "items/move":
                    ed.move_items(path, body.get("ids"), body.get("delta"))
                elif action == "items/split":
                    return {"ok": True} | ed.split_items(path, body.get("ids"), body.get("at"))
                elif action == "items/trim":
                    return {"ok": True} | ed.trim_items(path, body.get("ids"), body.get("at"), body.get("side"))
                elif action == "items/length":
                    ed.set_length(path, body.get("ids"), body.get("bars"))
                elif action == "items/delete":
                    ed.delete_items(path, body.get("ids"))
                elif action == "item/set":
                    ed.set_item(path, body.get("id"), body.get("solo"), body.get("gain"))
                elif action == "fade/add":
                    return {"ok": True, "id": ed.add_fade(path, body["start"], body["end"], body.get("from", 1.0),
                                                          body.get("to", 0.0), body.get("groups"))}
                elif action == "fade/record":
                    return {"ok": True, "count": ed.record_fades(path, body.get("moves"), body.get("take"))}
                elif action == "fade/set":
                    ed.set_fade(path, body.get("id"), body.get("from"), body.get("to"), body.get("groups"))
                elif action == "home/add":
                    return {"ok": True, "id": ed.add_home(path, body["start"], body["end"], body.get("look", "wave"),
                                                          body.get("lamps"), body.get("colors"), body.get("level", 1.0))}
                elif action == "item/tune":
                    ed.tune(path, body.get("id"), {k: v for k, v in body.items() if k not in ("path", "id")})
                elif action == "fx/add":
                    return {"ok": True, "id": ed.add_fx(path, body.get("effect"), body["start"], body["end"], body.get("level", 1.0))}
                elif action == "fx/set":
                    ed.set_fx(path, body.get("id"), body.get("level"))
                elif action == "home/set":
                    ed.set_home(path, body.get("id"), {k: v for k, v in body.items() if k not in ("path", "id")})
                elif action == "home/auto":
                    ed.set_home_auto(path, body.get("on"))
                elif action == "rezyseria/pin":
                    return {"ok": True} | ed.director_pin(path, body)
                elif action == "rezyseria/variant":
                    return {"ok": True} | ed.director_variant(path, body)
                elif action == "rezyseria/drop":
                    return {"ok": True} | ed.director_drop(path, body)
                elif action == "rezyseria/reprises":
                    return {"ok": True} | ed.director_reprises(path, body)
                elif action == "rezyseria/link":
                    return {"ok": True} | ed.director_link(path, body)
                elif action == "rezyseria/template/save":
                    return {"ok": True} | ed.save_transition_template(path, body)
                elif action == "rezyseria/template/apply":
                    return {"ok": True} | ed.apply_transition_template(path, body)
                elif action == "sections/hear":
                    ed.hear_sections(path)
                elif action == "sections":
                    ed.set_sections(path, [Section(str(s["kind"]), int(s["start_bar"]), int(s["end_bar"]))
                                           for s in body.get("sections") or []])
                elif action == "style":
                    ed.set_style(path, str(body.get("style", "")))
                elif action == "dynamics":
                    ed.set_dynamics(path, body.get("on"))
                elif action == "style-block":
                    ed.put_style(path, str(body.get("style", "")), body.get("start"), body.get("end"), body.get("was"))
                elif action == "style-block/delete":
                    ed.delete_style(path, body.get("start"))
                elif action == "preset/save":
                    from . import presets
                    was = str(body["was"]) if body.get("was") else None
                    try:
                        name = presets.save(body.get("name", ""), body.get("spec"), was)
                    except (ValueError, OSError) as error:
                        raise EditorError(str(error))
                    if body.get("use"):
                        try:
                            ed.use_preset(path, name, was)
                        except EditorError as error:
                            raise EditorError(f"Preset zapisany, ale ten utwór został po staremu: {error}")
                elif action == "preset/delete":
                    from . import presets
                    try:
                        presets.delete(str(body.get("name", "")))
                    except (ValueError, OSError) as error:
                        raise EditorError(str(error))
                elif action == "preset/use":
                    ed.use_preset(path, str(body.get("name", "")))
                elif action == "proposal/preview":
                    live.proposal_preview = path if body.get("on", True) else None
                    live.forget_track(path)
                elif action in ("proposal/accept", "proposal/reject"):
                    if action == "proposal/accept" and any(_same_track(p, path) for p, _ in ed.open):
                        raise EditorError("najpierw zakończ otwarte nagranie")
                    ed.accept(path, body.get("version")) if action == "proposal/accept" else live.library().reject(path)
                    if action == "proposal/accept":
                        live._library_at = -1e9
                    live.playlist_review.resolved(path, accepted=action == "proposal/accept")
                    if live.proposal_preview and _same_track(live.proposal_preview, path):
                        live.proposal_preview = None
                    live.forget_track(path)
                else:
                    raise Rejected(404, "nie ma")
        except EditorError as error:
            raise Rejected(400, str(error))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
            raise Rejected(400, f"złe dane: {error}")
        except OSError as error:
            raise Rejected(500, not_saved(error))
        return {"ok": True}

    def _autoloops_post(self, action: str, body: dict) -> tuple[int, dict, None]:
        live, player = self.live, self.live.autoloops
        if action in ("another", "leave"):
            try:
                live.another_loop() if action == "another" else live.leave_loops()
            except ValueError as error:
                raise Rejected(409, str(error))
            return 200, {"ok": True}, None
        try:
            with live.lock:
                if action in ("play", "stop", "next", "prev"):
                    live.loops_by_itself = live._rescue = False      # your word: the next track does not undo it
                if action == "play":
                    player.play(str(body.get("bank", "")), body.get("index"))
                elif action == "stop":
                    player.stop()
                elif action == "next":
                    player.next()
                elif action == "prev":
                    player.prev()
                elif action == "repeat":
                    player.set_repeat(bool(body.get("on")))
                elif action == "mode":
                    if "mode" in body:
                        player.set_mode(str(body["mode"]))
                    if "scope" in body:
                        player.set_scope(str(body["scope"]))
                else:
                    raise Rejected(404, "nie ma")
        except (ValueError, TypeError) as error:
            raise Rejected(400, str(error))
        return 200, {"ok": True}, None

    def _looks_post(self, path: str, body: dict, now: float) -> tuple[int, dict, None]:
        live, deck = self.live, self.live.looks
        if path == "/bank/backdrop":
            live.set_backdrop(bool(body.get("on")))
            return 200, {"ok": True}, None
        action = path[len("/looks/"):]
        bank, slot = str(body.get("bank", "")), body.get("slot")
        try:
            with live.lock:
                if action == "clear":
                    deck.clear()
                elif action == "toggle":
                    deck.toggle(bank, slot, now)
                elif action == "press":
                    if not deck.press(bank, slot, now):
                        return 200, {"ok": False, "error": "chwila przerwy po strobo/dymie"}, None
                elif action == "keepalive":
                    deck.keepalive(bank, slot, now)
                elif action == "release":
                    deck.release(bank, slot, now)
                elif action == "hide":
                    deck.hide(bank, slot, bool(body.get("hidden")))
                else:
                    raise Rejected(404, "nie ma")
        except (ValueError, TypeError) as error:
            raise Rejected(400, str(error))
        return 200, {"ok": True}, None


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def lan_ips() -> list[str]:
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []
    return [ip for ip in ips if ip.startswith(("192.168.", "10.", "172."))]


class LiveServer(ThreadingHTTPServer):
    """A page asks for thirty files at once; with the usual queue of 5 some were turned away and the page never started."""
    request_queue_size = 128
    daemon_threads = True


def make_live_server(live: Live, host: str = "127.0.0.1", port: int = 8765, lamps=None):
    audio = Path(live.show.track["path"])
    handler = type("LiveShowHandler", (LiveHandler,), {"live": live, "data_dir": SIM / "data",
                                                       "audio_path": audio})
    server = LiveServer((host, port), partial(handler, directory=str(SIM)))

    def fatal(error: str) -> None:
        # The ticker already tried a dark frame; stop serving so the caller's
        # `with Micro()` exits and sends its blackout frames too.
        print(f"BŁĄD pętli świateł: {error} — zatrzymuję program, lampy wygaszone.", flush=True)
        threading.Thread(target=server.shutdown, daemon=True).start()

    live.start(lamps, on_fatal=fatal)
    return server


def let_go(live, wait: float | None = None) -> None:
    """The home lamps go back to what they showed before the show; all at once, each kind in its own time."""
    parts = [threading.Thread(target=part.close, daemon=True) for part in (live.home_out, live.ha) if part is not None]
    for thread in parts:
        thread.start()
    for thread in parts:
        thread.join(wait)


def lights_out(live) -> None:
    """The program ends: the stage goes dark first (that takes a moment), then the home lamps go back."""
    if live.lamp_line is not None:
        live.lamp_line.close()
    let_go(live)


def on_window_closed(what) -> None:
    """Closing the console window is how the program is turned off: Windows then leaves about five seconds."""
    import ctypes
    if not hasattr(ctypes, "WinDLL"):
        return

    def handler(event):
        if event in (2, 5, 6):                        # the window closed, logging off, shutting down
            done = threading.Thread(target=what, daemon=True)
            done.start()
            done.join(4.5)
        return False                                  # and Windows goes on closing the program
    on_window_closed.kept = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(handler)
    ctypes.WinDLL("kernel32").SetConsoleCtrlHandler(on_window_closed.kept, 1)


def _stage():
    """What opens the way to the stage lamps: the USB interface or the Art-Net node of the settings."""
    if OUTPUT["artnet"]:
        from .artnet import ArtNet
        return lambda: ArtNet(ROOM["artnet"]["host"], ROOM["artnet"]["universe"])
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from ssdmx import Micro
    return Micro


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Pokaz na żywo z panelem operatora")
    parser.add_argument("--show", help="plik pokazu, od którego program zaczyna; bez niego przykładowy utwór")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--lan", action="store_true", help="panel dostępny w sieci domowej")
    parser.add_argument("--lamps", action="store_true", help="wysyłaj na prawdziwe lampy sceny (musi być też włączone w ustawieniach: output.stage)")
    parser.add_argument("--vdj", nargs="?", const="VDJ2Lightshow", default=VIRTUALDJ["midi_port"] or None, metavar="PORT",
                        help="pozycję utworu bierz z VirtualDJ (port loopMIDI); zwykle z ustawień: virtualdj.midi_port")
    parser.add_argument("--ha", action="store_true", help="światła przez Home Assistant (musi być też włączone w ustawieniach)")
    parser.add_argument("--home", action="store_true", help="lampy Hue i Govee (muszą być też włączone w ustawieniach)")
    args = parser.parse_args(argv)
    for asked, there, name in ((args.lamps, OUTPUT["stage"] or OUTPUT["artnet"], "stage albo artnet"), (args.ha, OUTPUT["home_assistant"], "home_assistant"),
                               (args.home, OUTPUT["hue"] or OUTPUT["govee"], "hue albo govee")):
        if asked and not there:                       # two keys on purpose: the file and the start
            raise SystemExit(f"Prawdziwe lampy są wyłączone w ustawieniach (output: {name}). Nic nie zostało wysłane.")
    if args.ha:
        from .ha import HaLights, load_key
        ha_key = load_key(KEYS / "ha.json")

    from . import example, vdj_library
    from .autoloops import load_bank as load_autoloops
    from .vdj_db import load_tracks
    rig = Rig.load()
    autoloops = load_autoloops(rig)
    if args.show:
        show = load_show(args.show)
        errors = validate(show, rig)
        if errors:
            raise SystemExit("pokaz łamie zasady:\n" + "\n".join(errors))
        if not Path(show.track["path"]).is_file():
            print(f"UWAGA: nie znaleziono pliku utworu {show.track['path']} — symulator będzie bez dźwięku.")
    else:
        example.make()
        show = example.show(rig, autoloops)
    live = Live(show, rig, rig.cal, bank=load_bank(OUT / "static-looks.json", rig), autoloops=autoloops)
    live.settings_path = OUT / "suwaki.json"
    live.load_settings()
    live.own_show()
    live.library_dbs, live.vdj_docs = vdj_library.databases(), vdj_library.folder()
    for database in reversed(live.library_dbs):           # the first one named counts first
        live.tracks |= load_tracks(database)
    live.from_vdj = dict(live.tracks)
    if ROOM["music"]["folders"]:
        from .own_music import OwnMusic
        live.music = OwnMusic(OUT, ROOM["music"]["folders"], live.take_music)
        live.library_dbs.append(live.music.database)
        live.take_music()
    for db in live.library_dbs[:len(vdj_library.databases())]:
        if not Path(db).is_file():
            print(f"UWAGA: nie ma teraz bazy VirtualDJ {db}. Gdy dysk się pojawi, jej utwory dojdą same.")
    if vdj_library.databases():
        live.watch_tracks()
    live.grids = {key: track.grid for key, track in live.tracks.items()}
    if not args.show:
        example.listen(live)
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    close_midi = None
    if args.vdj:
        from .vdj_follow import Follower, connect
        from .vdj_midi import open_input
        before = live.source, live.follower
        try:
            close_midi = open_input(args.vdj, *connect(live, Follower(show.track["path"])))
            print(f"Pozycję utworu biorę z VirtualDJ (port {args.vdj}); siatka rytmu znana dla {len(live.grids)} utworów.")
        except (OSError, RuntimeError, SystemExit) as error:     # no loopMIDI: the editor and the simulator still work
            live.source, live.follower = before
            print(f"UWAGA: bez VirtualDJ ({error}). Utwory zagrasz w Edycji.")

    def serve(lamps=None) -> None:
        server, served = None, False
        try:                                          # whatever fails from here on, it ends in darkness
            server = make_live_server(live, host, args.port, lamps)
            from .moved import look_after
            for path in look_after(Path(live.shows_dir).parent.parent, live.shows_dir, live.analysis_dir, live.tracks):
                live.forget_track(path)
            print(f"Symulator: http://127.0.0.1:{args.port}/live.html")
            if args.lan:
                for ip in lan_ips():
                    print(f"Panel w sieci: http://{ip}:{args.port}/panel.html")
            print(f"Kod panelu: {live.code}", flush=True)
            if args.ha:
                live.ha = HaLights(*ha_key, rig)
            else:
                from .ha import Rehearsal
                live.ha = Rehearsal(rig)
            keep = None
            if args.ha or args.home:                      # however the program ends, the home lamps go back
                from .afterwards import Keep, watch
                keep = Keep(KEYS / "swiatla-przed-pokazem.json")
                live.ha.keep = keep if args.ha else None
                watch(keep.path)
            live.ha.start()
            if args.lamps:
                from .mirror import Smoke
                live.smoke = Smoke()
            if args.home:
                from .home_out import HomeOut
                hue = KEYS / "hue.json"
                mine = [lamp for lamp in live.home.lamps if OUTPUT["hue"] and lamp["kind"] == "spot" or OUTPUT["govee"] and lamp.get("govee")]
                live.home_out = HomeOut.make(mine, json.loads(hue.read_text(encoding="utf-8")) if hue.is_file() else None)
                for part in live.home_out.parts:
                    part.keep = keep
                live.home_out.start()
            if args.ha or args.home or args.lamps:
                on_window_closed(lambda: lights_out(live))
            if live.music is not None:
                live.music.start(live.from_vdj)
            served = True
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            live.stop()
            lights_out(live)
            if live.music is not None:
                live.music.stop()
            if server is not None:
                server.shutdown() if served else server.server_close()
            if close_midi:
                close_midi()

    if args.lamps:
        from .stage_line import StageLine
        live.lamp_line = StageLine(_stage(), risky=risky(rig).values()).start()
        serve(live.lamp_line)
    else:
        serve()


if __name__ == "__main__":
    main()
