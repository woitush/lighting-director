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
from urllib.parse import urlsplit

from .effects import EFFECTS, Ctx, FixtureState
from .crossfade import Pour, pour_home, pour_once
from .engine import STROBE_ON_FRACTION, render, to_dmx
from .autoloops import BANKS as AUTOLOOP_BANKS, Player, render_autoloop
from .looks import Deck, load_bank
from .moves import check as check_move
from .grid import Grid
from .export import OUT, rig_json, show_meta
from .operator import HEAD_TARGETS, Operator, apply_operator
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
AUDIO_TYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".wav": "audio/wav",
               ".flac": "audio/flac", ".aif": "audio/aiff", ".aiff": "audio/aiff", ".ogg": "audio/ogg"}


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
        from .mixer import DEFAULT as MIX_DEFAULT
        self.mix = dict(MIX_DEFAULT)              # the Występ page's live mixer (never in a show)
        from .mixer import MotionClock
        self.motion_show = MotionClock(step_max=0.5)        # the movement rate over a show (seconds)
        self.motion_loops = MotionClock(step_max=0.5)       # ... over the autoloops (bars)
        self.wave_lock = threading.Lock()         # one sound picture read at a time, outside self.lock
        self.shows_dir = OUT / "shows" / "tracks"     # your saved shows, one per track
        self.analysis_dir = OUT / "analysis"          # your corrected sections, one per track
        self.style: str | None = None                 # of tracks without a saved show; None: "mój", else "bigroom"
        self.track_shows: dict[str, object] = {}      # track path -> Show (or None), made once
        self.proposal_preview: str | None = None      # track whose agent proposal plays instead of your show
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
        self.sim_cal.setdefault("fog", {"channel": 1, "on": 255})["verified"] = True
        # A laser without an approved setting still shows in the simulator (as a plain beam); the lamps' own
        # calibration (self.cal) never gets this entry, so the real one stays dark.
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
        self.op = Operator(show.grid.seconds_per_bar)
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
        if strips is not None:                            # they do not come back by themselves (agreed with Home Assistant)
            row("Listwy", strips.active, strips.joining, f"{strips.why or 'nie odpowiadają'}. Wrócą po ponownym włączeniu programu.")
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
            if self.settings_path is not None:
                part = self.settings_path.with_suffix(".tmp")
                part.write_text(json.dumps({"lead": self.lead}, indent=1), encoding="utf-8")
                part.replace(self.settings_path)

    def load_settings(self) -> None:
        try:
            self.set_lead(json.loads(self.settings_path.read_text(encoding="utf-8"))["lead"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass                                      # none yet, or a broken file: the light goes with the music

    def _ahead(self, playing: bool) -> tuple[float, float]:
        """(stage, home) seconds ahead of the music; a paused track is shown exactly where it stands."""
        return (self.lead["stage"] / 1000, self.lead["home"] / 1000) if playing else (0.0, 0.0)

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
                return self._finish(base, bar, seconds, now, ahead=self._show_ahead(show, seconds - stage + home, None), home=self._desk_home(seconds - stage + home))
            stage, at_home = self._ahead(self.transport.playing)
            seconds = self._position(now) + stage
            bar = self._looks_bar(seconds, now)
            beat_seconds = now                        # strobes go by real time: a deck running faster does not strobe faster
            clock, self._bar_s = now if self.transport.playing else None, self._grid().seconds_per_bar
            mix = self.mix
            beside = self.follower.other(now) if self.follower is not None else None
            self._prepare_decks()
            free = self._free_track()
            track_show = self._track_show(free) if free else None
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
                base = render(self.show, self.rig, seconds, mix=mix | {"motion_offset": ahead}, clock=clock)
                coming = self.show
            elif self.preview is None and track_show is not None:
                try:
                    ahead = self.motion_show.offset_at(seconds, mix["move_rate"], free)
                    base = render(track_show, self.rig, seconds, mix=mix | {"motion_offset": ahead}, clock=clock)
                    coming = track_show
                except Exception as error:            # one bad show must never stop the lights
                    self._broken(free, f"pokaz tego utworu ma błąd ({error!r})")
                    base = {key: FixtureState() for key in self.rig.fixtures}
            else:
                base = {key: FixtureState() for key in self.rig.fixtures}
            over = None
            if coming is not None and self.transport.playing:
                self._rest_strobe(base, free or "own", coming.grid.seconds_per_bar, now)
                over = self._over(beside, mix, now) if beside else None
            if over is None:
                self.pour.forget()
            else:
                self.pour.into(base, over["frame"], over["share"], self.rig, now)
            self._rest(base, self.transport.playing)
            # The mixer is for the show: not over the head preview (Pozycje) or the looks' plain backdrop.
            return self._finish(base, bar, beat_seconds, now, seconds,
                                mixed=self.preview is None and not self.backdrop,
                                ahead=self._show_ahead(coming if self.transport.playing else None, seconds - stage + at_home, mix),
                                home=(coming, seconds - stage + at_home, mix, ()) if coming is not None else None, over=over)

    def _rest(self, base: dict, playing: bool) -> None:
        """While the music stands, no smoke and no laser of the show stays on; a laser key that is held still shows."""
        if playing:
            return
        held = {entry[0].params.get("laser") for entry in self.audition.values()}
        for key, state in base.items():
            if self.rig.fixtures[key].kind in ("fog", "laser") and key not in held:
                state.intensity = 0.0

    # ---- two decks at once
    def _over(self, beside: tuple, mix: dict, now: float) -> dict | None:
        """The show of the deck that does not lead, at its own place in its own track; None: nothing to pour in."""
        _, path, seconds, share = beside
        seconds += self._ahead(self.transport.playing)[0]
        show = self._ready_show(path)
        if show is None:
            return None
        try:
            frame = render(show, self.rig, seconds, mix=mix)
        except Exception as error:                    # noqa: BLE001 — a bad show beside never stops the leading one
            path = self.canonical(path)
            self.track_errors[path], self.track_shows[path] = f"pokaz tego utworu ma błąd ({error!r})", None
            return None
        self.pour.soften(path, frame, now, self._home_own((show, seconds, mix, ()), now))
        return {"show": show, "seconds": seconds, "share": share, "frame": frame, "mix": mix}

    def _rest_strobe(self, base: dict, track: str, seconds_per_bar: float, now: float) -> None:
        """The pause after a strobe holds across tracks too: the next show's strobe waits it out as a steady light.
        The owner's own strobes neither wait nor make the others wait."""
        flashing = [state for state in base.values() if state.strobe_hz > 0 and not state.own_strobe]
        if not flashing:
            return
        last = self._strobed
        if last is not None and last[0] != track and 0 <= now - last[1] < STROBE_MIN_GAP_BARS * seconds_per_bar:
            for state in flashing:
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

    def _home_own(self, home, now: float) -> dict:
        """The home lamps' own part of the show (home_show.py) under the operator's hand; {}: they follow the stage,
        as they do under looks, a flash or a head preview. A blackout is theirs too, whatever else is held."""
        if "blackout" in self.op.active(now):
            return dict.fromkeys(self.home.now, (0.0, 0.0, 0.0))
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
                mixed: bool = False, ahead=None, home=None, over: dict | None = None):
        """Head preview, looks, the live mixer (mixed: not while Edycja plays) and the operator over a frame;
        (simulator frame, lamp frame). Under self.lock."""
        if self.preview is not None:
            params = self.preview | {"level": 0.9, "color": "#ffffff"}
            preview_bar = bar if seconds is None else self._preview_bar(seconds, now)
            EFFECTS["move"](Ctx(self.rig, base, params, preview_bar, None))
        state = self._layers(base, bar, beat_seconds, now, mixed)
        self.warden.step(state, self.rig, now, self._bar_s)
        if self.op.master <= 0:                       # a laser cannot be dimmed, but "everything dark" means it too
            for key, fixture in self.rig.fixtures.items():
                if fixture.kind == "laser":
                    state[key].intensity = 0.0
        # The operator's strobe switches the lamps on and off itself: the home lamps wait it out.
        own = self._home_own(home, now)
        if over is not None:
            own = pour_home(own, self.pour.soft_home, over["share"], self.home.target(state))
        self.home.step(state, now, hold="strobe" in self.op.active(now) and "blackout" not in self.op.active(now), own=own)
        if self.home_out is not None:
            self.home_out.see(self.home.now)
        if self.ha is not None:
            self.ha.see(state, now, own)
            self._ha_ahead(ahead, now, mixed, home, over)
        sim = to_dmx(state, self.rig, self.sim_cal, self.head_ways)
        lamps = guard(to_dmx(state, self.rig, self.cal, self.lamp_ways), self.cal, self.rig)
        if self.smoke is not None and self.rig.fog:
            self.smoke.step(lamps[self.rig.fixtures[self.rig.fog].start + self.cal["fog"]["channel"] - 2] / 255, now)
        return sim, lamps

    def _layers(self, base: dict, bar: float, beat_seconds: float, now: float, mixed: bool) -> dict:
        """Looks, the live mixer and the operator over the show's frame."""
        self.looks.apply(base, self.rig, bar, beat_seconds, now, self.mix["strobe_rate"] if mixed else 1.0)
        if mixed:
            from .mixer import apply_groups
            apply_groups(base, self.mix)              # before the operator: the safety rules come last
        own_uv = {key: s.uv for key, s in base.items() if s.uv > 0}
        state = apply_operator(base, self.op, self.rig, now)
        fog = self.rig.fog
        if "blackout" in self.op.active(now):
            if fog:
                state[fog].intensity = 0.0            # the way to stop everything at once
        else:
            for key, uv in own_uv.items():             # the show's own UV, beside the operator's switch
                state[key].uv = max(state[key].uv, uv * self.op.master)
        if not self.mix["lasers"]:
            for key, fixture in self.rig.fixtures.items():
                if fixture.kind == "laser":
                    state[key].intensity = 0.0
        if fog and "fog" in self.op.active(now):
            state[fog].intensity *= self.mix["fog"]
        return state

    def _ha_ahead(self, ahead, now: float, mixed: bool, home=None, over: dict | None = None) -> None:
        """What the strips will need in a moment; a problem here only means they follow without the head start."""
        def frame(later):
            base, bar, seconds, beat, show = ahead(later)
            own = self._home_own((show, seconds, home[2], home[3]) if home else None, now)
            if over is None:
                return self._layers(base, bar, seconds, now, mixed), beat, own
            at = over["seconds"] + later
            pour_once(base, render(over["show"], self.rig, at, mix=over["mix"]), over["share"], self.rig)
            state = self._layers(base, bar, seconds, now, mixed)
            theirs = self._home_own((over["show"], at, over["mix"], ()), now)
            return state, beat, pour_home(own, theirs, over["share"], self.home.target(state))
        if "blackout" not in self.op.active(now) and self.op.active(now) & {"strobe", "flash"}:     # a moment of the operator's: the strips keep their colour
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
            show.track |= {"sense": beats.DEFAULT, "beats": heard}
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

        def work():
            from . import beats
            heard = beats.load(self.analysis_dir, path, track.grid, make=True)
            if compute_energy(self.analysis_dir, track) is None and heard is None:
                self.audio_jobs.pop(path, None)       # not read (its disk is away): the next time tries again
                return
            with self.lock:
                from .analysis import track_slug
                generated = not (Path(self.shows_dir) / f"{track_slug(path)}.json").is_file()
                editing = getattr(self, "_editor", None) is not None and any(
                    _same_track(p, path) for p, _ in self._editor.open)
                if generated and not editing:
                    self._forgot += 1
                    self.track_shows.pop(path, None)

        job = threading.Thread(target=work, name="audio", daemon=True)
        self.audio_jobs[path] = job
        job.start()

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
            status = self.op.status(now)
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
            track = self._track(now)
            bar = self.show.grid.bar_at(seconds)
            desk, on_air, mixing = None, self.vdj_on_air(), self._mixing()
            if self.desk_active(now):
                # The editor's player drives the lights: its track, time and bar (Występ says so).
                seconds, playing = self.desk.position(now), self.desk.playing
                name = Path(self.desk_path.replace("\\", "/")).name
                try:
                    grid = self.editor().show(self.desk_path).grid
                except Exception:
                    grid = self.show.grid
                bar = looks_bar = grid.bar_at(seconds)
                track = {"name": name, "bpm": round(grid.bpm, 2), "grid": True, "show": True, "desk": True}
                desk = {"name": name, "path": self.desk_path, "t": round(seconds, 3), "playing": playing}
        body = {"track": track, "t": round(seconds, 3), "bar": round(bar, 3), "desk": desk, "vdj_on_air": on_air, "mixing": mixing,
                "lines": self.lines(), "silent": self._silent, "playing": playing, "status": status, "note": note, "preview": preview,
                "preview_bar": round(preview_bar, 3) if preview_bar is not None else None,
                "looks": looks, "looks_bar": round(looks_bar, 3), "backdrop": backdrop, "autoloop": autoloop}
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

    def _run(self, lamps, on_fatal) -> None:
        interval = 1.0 / FPS
        next_tick = self.clock()
        tick = 0
        try:
            while self.running:
                now = self.clock()
                sim, lamp_frame = self.frames(now)
                if lamps is not None:
                    lamps.send(lamp_frame, now)
                full = self.event(now, sim)
                light = self.event(now, None) if tick % 4 == 0 else None
                for q, status_only in list(self.subscribers.items()):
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
        if cookie:
            self.send_header("Set-Cookie", f"{TOKEN_COOKIE}={cookie}; HttpOnly; SameSite=Strict; Path=/")
        self.end_headers()
        self.wfile.write(data)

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
            from urllib.parse import parse_qs
            given = parse_qs(self.path.partition("?")[2]).get("path", [""])[0]
            file = self._library_file(given)
            if file is None:
                return self._json(404, {"ok": False, "error": "tego pliku nie ma w bazie VirtualDJ"})
            return self._send_file(file, AUDIO_TYPES.get(file.suffix.lower(), "application/octet-stream"))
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
        if path == "/live/lead":
            if not self._ok():
                return self._json(403, {"ok": False, "error": "brak dostępu — podaj kod"})
            return self._json(200, {"lead": live.lead, "max": LEAD_MAX_MS})
        if path == "/live/lines":
            return self._json(200, {"lamps": live.lamp_line is not None, "lines": live.lines()})
        if path == "/live/rig.json":
            return self._json(200, rig_json(live.rig, live.sim_cal) | {"home": live.home.lamps})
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
        if path.startswith("/editor/"):
            if not self._ok():
                raise Rejected(403, "brak dostępu — podaj kod")
            return 200, self._editor_post(path[len("/editor/"):], body, now), None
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
        try:
            with live.lock:
                if action == "press":
                    name = str(body.get("name"))
                    off = name in ("strobe", "fog") and not live.rig.allow[name]
                    reason = "wyłączone w ustawieniach" if off else live.op.press(name, now)
                    return 200, {"ok": reason is None, "reason": reason}, None
                if action == "keepalive":
                    live.op.keepalive(str(body.get("name")), now)
                elif action == "release":
                    live.op.release(str(body.get("name")), now)
                elif action == "set":
                    live.op.set(**{k: body[k] for k in ("palette", "uv", "heads", "master") if k in body})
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
        if path == "/editor/wave":                    # the detailed sound picture: a few seconds the first time
            from .waveform import load_or_read_wave
            file = self._library_file(args.get("path", ""))
            if file is None:
                raise Rejected(404, "tego pliku nie ma w bazie VirtualDJ")
            with live.wave_lock:
                return {"wave": load_or_read_wave(live.analysis_dir, str(file))}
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
                return state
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
                        "home": live.home.bytes(live.home.target(frame, live.home_show.shine(show, bar)))}
        raise Rejected(404, "nie ma")

    def _editor_library(self) -> dict:
        """Every VirtualDJ track with its tags, plays and show status, plus the playlists and history days.
        Read again at most every 30 s (play counts change while you play), never under live.lock: reading both
        databases takes up to a second and the lights must not wait. A database caught while VirtualDJ writes
        it keeps the last good library."""
        from . import vdj_library
        live, now = self.live, self.live.clock()
        with live.library_lock:
            revision = live._music_revision
            if live._library is None or now - live._library_at > 30.0 or revision != live._library_music_revision:
                try:
                    rows = vdj_library.load_library(live.library_dbs)
                except Exception as error:             # half-written XML and the like
                    if live._library is None:
                        raise Rejected(503, f"bazy VirtualDJ nie da się teraz przeczytać ({error}); spróbuj za chwilę")
                else:
                    live._library = [r | {"show": vdj_library.show_status(r["path"], live.shows_dir, r["has_grid"])}
                                     for r in rows]
                    live._library_music_revision = revision
                live._library_at = now
            tracks = live._library
            music = live.music.status() if self._local() and live.music else None
            if music is not None and revision != live._music_revision:
                # The last track can become ready during the library read. Keep the editor polling until it sees it.
                music["scanning"] = True
        docs = Path(live.vdj_docs) if live.vdj_docs else None
        return {"tracks": tracks, "music": music,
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
                    grid = ed.show(path).grid
                    # Stop also when Edycja stood paused so long that it gave the lights back: it recorded, it knows where.
                    paused = action == "stop" and live._desk_fresh(now) and not live.vdj_on_air()
                    if (live.desk_active(now) or paused) and _same_track(live.desk_path, path):
                        # The editor's player: record where it plays; on pause keys only light, never record.
                        if action == "rec" and body.get("down", True) and not live.desk.playing:
                            raise Rejected(409, "pauza: klawisze tylko podglądasz, nagrywa się przy graniu")
                        bar = grid.bar_at(live.desk.position(now) - latency)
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
                elif action == "fx/add":
                    return {"ok": True, "id": ed.add_fx(path, body.get("effect"), body["start"], body["end"], body.get("level", 1.0))}
                elif action == "fx/set":
                    ed.set_fx(path, body.get("id"), body.get("level"))
                elif action == "home/set":
                    ed.set_home(path, body.get("id"), {k: v for k, v in body.items() if k not in ("path", "id")})
                elif action == "home/auto":
                    ed.set_home_auto(path, body.get("on"))
                elif action == "sections":
                    ed.set_sections(path, [Section(str(s["kind"]), int(s["start_bar"]), int(s["end_bar"]))
                                           for s in body.get("sections") or []])
                elif action == "style":
                    ed.set_style(path, str(body.get("style", "")))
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
                    ed.accept(path, body.get("version")) if action == "proposal/accept" else live.library().reject(path)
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


def make_live_server(live: Live, host: str = "127.0.0.1", port: int = 8765, lamps=None):
    audio = Path(live.show.track["path"])
    handler = type("LiveShowHandler", (LiveHandler,), {"live": live, "data_dir": SIM / "data",
                                                       "audio_path": audio})
    server = ThreadingHTTPServer((host, port), partial(handler, directory=str(SIM)))
    server.daemon_threads = True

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
