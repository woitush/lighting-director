"""Drive the live show from what VirtualDJ is playing (feed: lightshow.vdj_midi).

The lights follow the deck that is on air (playing and audible), whatever
track it holds; `path` says which track that is. A track cued in headphones
does not move the lights. With nothing on air the show's own track is
preferred, so pausing it leaves the show where it stopped.

While you mix, both decks are on air. One of them leads: the transport is its,
and so are the heads' moves, strobes and flashes. The newer track takes the
lead at the start of one of its phrases once it is as loud as the older one,
at its next bar once it clearly drowns the older one, at once when the older
one goes silent. How much of the other show is seen follows the faders
(`other`); when VirtualDJ does not send them, the lights go over to the newer
track by themselves in BLIND_S.

Time arrives as three 7-bit MIDI values, sent one after another, so a single
reading can be half old and half new (up to 16 s off). A reading close to
where the show already is counts at once; a jump (cue, seek) counts only when
a second reading confirms it.
"""

from __future__ import annotations

import math
import unicodedata

from .pult import PAD_NOTE
from .vdj_filter import filter_active
from .vdj_midi import Deck, DeckFeed, beat_availability, frequency_controls_known, stem_availability, stem_mix

PATH_CHARS = 120          # VirtualDJ sends at most this many characters of the path
JUMP_S = 0.25
PHRASE_BARS = 8
EVEN = 0.48               # the share from which the newer track counts as no quieter than the older one
BACK = 0.6                # ... and the older one as clearly louder, to take the lead back
DROWNS = 0.8              # no waiting for a phrase from here
WAIT_S = 20.0             # a looped track never reaches its next phrase: after this its next bar will do
SWING_S = 0.3             # the shortest way from one show to the other (a slammed crossfader must not flash the room)
BLIND_S = 8.0             # the way over when VirtualDJ sends no faders
QUIET_S = 1.0             # a playing deck that says nothing for this long is not mixed in
CARRY_S = 3.0             # how long a deck's time runs on by itself between its reports
RHYTHM_MODES = ("auto", "a", "b")
RHYTHM_SHARE = 0.6        # a clear advantage, with a neutral band around the middle
RHYTHM_FALLBACK_S = 0.3   # no beat grid: don't switch on a single transient control value


def _norm(path: str) -> str:
    return path.replace("/", "\\").strip().lower()


def _ascii(path: str, fold: bool) -> str:
    """The path as 7-bit MIDI can carry it: letters with marks folded (ë -> e, ł -> l) or dropped, and what
    MIDI could not carry ('?', the replacement character) left out."""
    if fold:
        path = unicodedata.normalize("NFKD", path.replace("ł", "l").replace("Ł", "L"))
    return "".join(c for c in path if c.isascii() and c != "?")


def same_track(received: str | None, track_path: str) -> bool:
    if not received:
        return False
    got, want = _norm(received), _norm(track_path)
    cut = len(received) >= PATH_CHARS
    if got == want or (want.startswith(got) and (cut or want[:PATH_CHARS].rstrip() == got)):
        return True                                   # cut at 120; a space there arrives as 119 characters
    cut = cut or (len(want) > PATH_CHARS and len(received) >= PATH_CHARS - 3)
    # Polish and other letters with marks: VirtualDJ's MIDI carries 7 bits, so they arrive replaced, dropped or
    # without their marks. Compared without them (only when something was lost on the way).
    if got.isascii() and "\ufffd" not in got and want.isascii():
        return False
    got = _ascii(got, False)
    for candidate in (_ascii(want, True), _ascii(want, False)):
        if (candidate.startswith(got) if cut else got == candidate):
            return True
    return False


class Clock:
    """Where one deck is, from its own readings; a jump counts when a second reading confirms it."""

    def __init__(self):
        self.at, self.when, self.pending, self.heard = None, 0.0, None, None

    def hear(self, seconds: float, now: float, playing: bool) -> None:
        self.heard = now
        for known in ((self.at, self.when), self.pending):
            if known and known[0] is not None \
                    and abs(seconds - known[0] - (now - known[1] if playing else 0.0)) <= JUMP_S:
                self.at, self.when, self.pending = seconds, now, None
                return
        self.pending = (seconds, now)

    def position(self, now: float, playing: bool) -> float | None:
        if self.at is None:
            return None
        return self.at + (min(max(0.0, now - self.when), CARRY_S) if playing else 0.0)


class Follower:
    def __init__(self, track_path: str):
        self.track_path = track_path
        self.feed = DeckFeed()
        self.pending: tuple[float, float] | None = None       # (seconds, when) of an unconfirmed jump
        self.path: str | None = None                          # track on the deck being followed
        self.lead: int | None = None                          # the deck that leads, while something is on air
        self.bar_of = None                                    # (path, seconds) -> bar of that track, set by connect
        self.clocks = {n: Clock() for n in self.feed.decks}
        self._held: dict[int, str | None] = {}                # deck -> the track its clock belongs to
        self._since: dict[int, float] = {}                    # deck on air -> since when
        self._waiting: tuple | None = None                    # (deck, since, its phrase, its bar) before it takes over
        self._second = 0.0                                    # how much of deck 2 is seen, 0..1
        self._moved: float | None = None                      # when _second was last worked out; None: start afresh
        self._rhythm_deck: int | None = None
        self._rhythm_pending: tuple[int, str | None, str, int | None, float] | None = None
        self._rhythm_follows_visual = True

    # ---- two decks at once
    def _listen(self, now: float) -> None:
        for n, deck in self.feed.decks.items():
            if self._held.get(n) != deck.path:
                self._held[n], self.clocks[n] = deck.path, Clock()
            clock = self.clocks[n]
            if deck.time_ms is not None and deck.time_at is not None and deck.time_at != clock.heard:
                clock.hear(deck.time_ms / 1000, deck.time_at, deck.playing)
            if deck.playing and deck.audible and deck.path:
                self._since.setdefault(n, now)
            else:
                self._since.pop(n, None)

    def _share(self, number: int) -> float:
        """How loud the deck is next to the other one, 0..1 (both on air)."""
        mine, theirs = self.feed.loudness(number), self.feed.loudness(3 - number)
        return mine / (mine + theirs) if mine + theirs > 0 else 0.5

    def _newer(self) -> int:
        return max(self._since, key=lambda n: (self._since[n], n == self.lead))

    def _choose(self, now: float) -> None:
        """Which deck leads now."""
        on_air = list(self._since)
        if self.lead not in on_air:
            self.lead = max(on_air, key=lambda n: (self._share(n) if len(on_air) > 1 else 1.0, -self._since[n]),
                            default=None)
            self._waiting = None
        if len(on_air) < 2:
            self._waiting = None
            return
        other = 3 - self.lead
        newer, share = self._newer() == other, self._share(other)
        if not self.feed.faders_known:
            share = 1.0 if newer else 0.0
        deck, seconds = self.feed.decks[other], self.clocks[other].position(now, True)
        if share < (EVEN if newer else BACK) or seconds is None:
            self._waiting = None
            return
        bar = self.bar_of(deck.path, seconds) if self.bar_of else None
        if bar is None:                              # nothing to count its bars by
            self.lead, self._waiting = other, None
            return
        bar, phrase = math.floor(bar), math.floor((bar - 1) / PHRASE_BARS)
        since, phrase_was, bar_was = self._waiting or (now, phrase, bar)
        hurry = now - since > WAIT_S or share >= DROWNS and self.feed.faders_known
        if phrase != phrase_was or hurry and bar != bar_was:
            self.lead, self._waiting = other, None
        else:
            self._waiting = (since, phrase, bar)

    def _balance(self, now: float) -> None:
        """How much of deck 2 is seen: where the faders are, reached no faster than SWING_S."""
        if self.lead is None:                         # silence: the next track starts by itself, nothing to pour
            self._moved = None
            return
        pace = SWING_S
        if len(self._since) < 2:
            goal = float(self.lead == 2)
        elif self.feed.faders_known:
            goal = self._share(2)
        else:
            goal, pace = float(self._newer() == 2), BLIND_S
        step = 1.0 if self._moved is None else max(0.0, now - self._moved) / pace
        self._moved = now
        self._second += max(-step, min(step, goal - self._second))

    def other(self, now: float) -> tuple[int, str, float, float] | None:
        """(deck, track, seconds, share 0..1) of the show seen beside the leading one; None: there is only one."""
        self._balance(now)
        if self.lead is None:
            return None
        n = 3 - self.lead
        deck, share = self.feed.decks[n], self.seen(n)
        seconds = self.clocks[n].position(now, deck.playing)
        if share < 0.005 or not deck.path or seconds is None or deck.playing and now - self.clocks[n].heard > QUIET_S:
            return None
        return n, deck.path, seconds, share

    def seen(self, number: int) -> float:
        """How much of the deck's show is seen now, 0..1."""
        return self._second if number == 2 else 1.0 - self._second

    def on_air(self) -> list[int]:
        """The decks heard now."""
        return sorted(self._since)

    def rhythm(self, now: float, mode: str = "auto") -> int | None:
        """Choose which track's analysed accents may play, independently of the colour blend."""
        available = [n for n in self._since if self.clocks[n].at is not None
                     and now - self.clocks[n].heard <= QUIET_S and self.feed.loudness(n) >= 0.005]
        visual = self.lead if self.lead in available else next(iter(available), None)
        if self._rhythm_deck not in available or len(available) < 2:
            self._rhythm_deck, self._rhythm_pending = visual, None
            self._rhythm_follows_visual = True
        if len(available) < 2:
            return self._rhythm_deck

        assert visual is not None
        automatic = self._automatic_rhythm() if mode == "auto" else None
        if mode == "auto" and automatic is None and self._rhythm_follows_visual:
            # The normal show leader already hands over on a phrase or bar when both decks are heard.
            self._rhythm_deck, self._rhythm_pending = visual, None
            return self._rhythm_deck
        goal = 1 if mode == "a" else 2 if mode == "b" else automatic or visual
        follows_visual = mode == "auto" and automatic is None
        if goal == self._rhythm_deck:
            self._rhythm_pending = None
            self._rhythm_follows_visual = follows_visual
            return self._rhythm_deck

        deck = self.feed.decks[goal]
        seconds = self.clocks[goal].position(now, True)
        bar = self.bar_of(deck.path, seconds) if self.bar_of else None
        boundary = math.floor((bar - 1) * (1 if mode == "auto" else 4) + 1e-6) if bar is not None else None
        target = (goal, deck.path, mode)
        previous = self._rhythm_pending
        if previous is None or previous[:3] != target:
            self._rhythm_pending = (*target, boundary, now)
        else:
            crossed = boundary is not None and previous[3] is not None and boundary != previous[3]
            unquantized = (boundary is None or previous[3] is None) and now - previous[4] >= RHYTHM_FALLBACK_S
            if crossed or unquantized:
                self._rhythm_deck, self._rhythm_pending = goal, None
                self._rhythm_follows_visual = follows_visual
        return self._rhythm_deck

    def _automatic_rhythm(self) -> int | None:
        first, second = self.feed.decks[1], self.feed.decks[2]
        levels = [beat_availability(deck) for deck in (first, second)]
        # If one deck explicitly lacks drums, let the other audible deck carry the anticipated rhythm
        # even when its mapper is still initializing. Neither position nor light changes without the usual quantization.
        if levels == [0.0, None]:
            return 2
        if levels == [None, 0.0]:
            return 1
        if None not in levels:
            gains = levels
            if all("freq_low" in deck.mixer for deck in (first, second)):
                gains = [min(gain, 2 * deck.mixer["freq_low"]) for gain, deck in zip(gains, (first, second))]
        else:
            # Fall back to like-for-like legacy signals when either deck lacks an extended beat picture.
            gains = [1.0, 1.0]
            for name in ("freq_low", "kick"):
                known = [stem_availability(deck).get("kick") if name == "kick" else
                         min(1.0, 2 * deck.mixer[name]) if name in deck.mixer else None for deck in (first, second)]
                if None not in known:
                    gains = [min(gain, value) for gain, value in zip(gains, known)]
        if gains[0] == gains[1] == 1.0:
            return None
        a = self.feed.loudness(1) * gains[0]
        b = self.feed.loudness(2) * gains[1]
        if a + b < 0.01:
            return self._rhythm_deck
        portion = b / (a + b)
        if portion > RHYTHM_SHARE:
            return 2
        if portion < 1.0 - RHYTHM_SHARE:
            return 1
        return self._rhythm_deck

    def rhythm_status(self, mode: str = "auto") -> dict:
        def telemetry(deck):
            data = dict(deck.mixer)
            ready = deck.stems_ready if deck.extended_stems_ready is None else deck.extended_stems_ready
            if ready is not None:
                data["stems_ready"] = ready
            if deck.filter_fx is not None or deck.filter_enabled is not None:
                data.update(filter_fx=deck.filter_fx, filter_enabled=deck.filter_enabled, filter_confirmed=filter_active(deck))
            if frequency_controls_known(deck):
                data["frequency_confirmed"] = True
            if deck.extended_stems_ready is not None:
                data.update(stem_levels=stem_availability(deck), stem_mix=stem_mix(deck))
            return data

        return {"mode": mode, "deck": self._rhythm_deck,
                "pending": self._rhythm_pending[0] if self._rhythm_pending else None,
                "telemetry": {str(n): telemetry(deck) for n, deck in self.feed.decks.items()}}

    def _deck(self) -> Deck | None:
        if self.lead is not None:
            return self.feed.decks[self.lead]
        loaded = [d for d in self.feed.decks.values() if d.path]
        loaded.sort(key=lambda d: (d.playing and d.audible, same_track(d.path, self.track_path), d.playing),
                    reverse=True)
        return loaded[0] if loaded else None

    def on_show_track(self) -> bool:
        return same_track(self.path, self.track_path)

    def bpm(self) -> float | None:
        deck = self._deck()
        return deck.bpm if deck else None

    def note(self) -> str | None:
        """A hint for the simulator when the lights cannot know what plays."""
        if any(d.time_ms is not None and d.path is None for d in self.feed.decks.values()):
            return "Nie wiem, jaki utwór leży na decku — załaduj go w VirtualDJ jeszcze raz."
        return None

    def follow(self, now: float, predicted: float, was_playing: bool = False) -> tuple[float, bool] | None:
        """(seconds, on air) for the transport, or None to leave it as it is."""
        led = self.lead
        self._listen(now)
        self._choose(now)
        deck = self._deck()
        if deck is None or deck.time_ms is None:
            self.pending, self.path = None, None
            return predicted, False
        self.path = deck.path
        seconds, on_air = deck.time_ms / 1000, deck.playing and deck.audible
        if on_air and was_playing and deck.time_at is not None:
            if now - deck.time_at > QUIET_S:
                return None                           # only the faders still speak: its time is not where it is
            seconds += max(0.0, now - deck.time_at)   # a fader's message between two of the time's
        if self.lead is not None and led is not None and self.lead != led:
            known = self.clocks[self.lead].position(now, True)      # it was listened to all along: no guessing
            if known is not None:
                self.pending = None
                return known, on_air
        if abs(seconds - predicted) <= JUMP_S:
            self.pending = None
            return seconds, on_air
        if self.pending is not None:
            then_s, then_t = self.pending
            expected = then_s + (now - then_t if deck.playing else 0.0)
            if abs(seconds - expected) <= JUMP_S:
                self.pending = None
                return seconds, on_air
        self.pending = (seconds, now)
        if was_playing and not on_air:          # paused / faded out: stop where the show is now
            return predicted, False
        return None


def connect(live, follower: Follower):
    """MIDI callbacks (for vdj_midi.open_input) that move live.transport."""
    live.source, live.follower = "vdj", follower
    follower.bar_of = live.bar_of
    shown = {"path": None}           # the track the lights' position belongs to (follower.path moves on earlier)

    def apply(t: float) -> None:
        before_path, before = shown["path"], live.transport.position(t)
        result = follower.follow(t, before, live.transport.playing)
        if result is not None:
            # Recording while VirtualDJ loops, jumps or brings in another track (on the same deck or mixed in
            # on the other one): what was open ends where the music was, never at the new place (a loop back
            # would cut it to nothing, a new track stretch it to its end).
            if before_path and (not follower.path or not same_track(follower.path, before_path)
                                or abs(result[0] - before) > JUMP_S):
                live._end_open_blocks(before_path, before)
            shown["path"] = follower.path
            live.transport.set(result[0], result[1], t)

    def on_short(status: int, data1: int, data2: int, t: float) -> None:
        if status in (0x80, 0x90) and PAD_NOTE <= data1 < PAD_NOTE + len(live.pads):
            live.pad(data1 - PAD_NOTE + 1, status == 0x90 and data2 > 0, t)
            return
        with live.lock:
            follower.feed.short(status, data1, data2, t)
            apply(t)

    def on_sysex(data: bytes, t: float) -> None:
        with live.lock:
            follower.feed.sysex(data, t)
            apply(t)

    return on_short, on_sysex
