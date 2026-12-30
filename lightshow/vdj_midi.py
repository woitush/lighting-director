"""What VirtualDJ is playing, read from its MIDI output (definition: vdj/Lightshow.xml).

    python -m lightshow.vdj_midi [--port VDJ2Lightshow]

VirtualDJ 2021 sends, per deck, on the loopMIDI port:
  CC base+0..2  elapsed time in ms ('absolute', i.e. position in the file), 3 × 7 bits
  CC base+3..5  elapsed time in ms as displayed (pitch-dependent), 3 × 7 bits
  CC base+6..7  BPM × 100, 2 × 7 bits
  CC base+8     on/off only (VirtualDJ sends an LED cc as 0 or 127) — unused
  CC base+9     the channel fader, 0..127
  CC base+A..F  optional EQ hi/mid/low, Color FX position, frequency low, kick stem (0..127)
  note base+0   playing, note base+1 audible (on air)
  note base+2   optional: stems are ready at the current position
  notes 0x40-0x4F  the controller's pads 1-8 and, with SHIFT, 9-16 (pad page vdj/Lightshow_pads.xml)
  CC 0x31/0x32  optional: whether the deck's Color FX is enabled (deck 1/2)
  CC 0x50..0x52 (deck 1), 0x60..0x62 (deck 2): optional frequency EQ and stem readiness
  CC 0x70..0x7B  optional effective stem amounts, zero when that stem is explicitly muted
  SysEx F0 7D <deck> <120 ASCII chars> F7   file path
  SysEx F0 7D <deck+16> <24 ASCII chars> F7  selected Color FX label
with base 0x10 for deck 1 and 0x20 for deck 2, and CC 0x30 the crossfader (0 = deck 1's side, 127 = deck 2's).
A fader VirtualDJ has not sent yet is unknown (None): it counts as open, the crossfader as centred.

Checked against VirtualDJ 2021: time is sent ~60×/s, highest
part first; BPM, play, audible and the path are sent only when they change.
"""

from __future__ import annotations

import argparse
import collections
from dataclasses import dataclass, field
import datetime as dt
from pathlib import Path
import queue
import threading
import time

from .settings import DATA

BASES = {1: 0x10, 2: 0x20}
CROSSFADER = 0x30
FILTER_SWITCH = {0x31: 1, 0x32: 2}
FILTER_LABEL_OFFSET = 0x10
FILTER_LABEL_SIZE = 24           # maximum, in case VirtualDJ omits trailing display spaces
MIXER_CONTROLS = ("eq_high", "eq_mid", "eq_low", "filter", "freq_low", "kick")
EXTENDED_MIXER_BASES = {1: 0x50, 2: 0x60}
EXTENDED_MIXER = ("freq_mid", "freq_high")
STEM_CONTROLS = ("kick", "hihat", "bass", "instru", "vocal", "rhythm")
EXTENDED_READY_OFFSET = len(EXTENDED_MIXER)
EFFECTIVE_STEM_BASES = {1: 0x70, 2: 0x76}
FREQUENCY_BANDS = ("low", "mid", "high")
LOG_DIR = DATA / "dzienniki"


@dataclass
class Deck:
    time_ms: int | None = None
    time_pitched_ms: int | None = None
    bpm: float | None = None
    position: float | None = None
    playing: bool = False
    audible: bool = False
    path: str | None = None
    fader: float | None = None       # the channel fader, 0..1; None: VirtualDJ has not said
    mixer: dict[str, float] = field(default_factory=dict)  # absent controls keep older VirtualDJ mappings valid
    stems_ready: bool | None = None
    extended_stems_ready: bool | None = None
    effective_stems: dict[str, float] = field(default_factory=dict)
    filter_enabled: bool | None = None
    filter_fx: str | None = None
    updated: float = 0.0
    time_at: float | None = None     # when time_ms last arrived


def _gain(knob: float) -> float:
    return max(0.0, min(1.0, 2.0 * knob))  # equal halves below/above unity; only attenuation changes the lights


def frequency_gains(deck: Deck) -> dict[str, float]:
    """Use only the explicit frequency links; a raw HI/MID/LOW knob may be mapped to stems."""
    mixer = getattr(deck, "mixer", {})
    return {band: _gain(mixer.get(f"freq_{band}", 0.5)) for band in FREQUENCY_BANDS}


def frequency_controls_known(deck: Deck) -> bool:
    """The older mapper had FreqLo only. A received FreqHi or FreqMid is unambiguous."""
    mixer = getattr(deck, "mixer", {})
    return "freq_high" in mixer or "freq_mid" in mixer


def stem_availability(deck: Deck) -> dict[str, float]:
    """Effective attenuation of confirmed components. Missing or unready telemetry stays unknown."""
    extended = getattr(deck, "extended_stems_ready", None)
    if extended is None:
        kick = getattr(deck, "mixer", {}).get("kick")
        return {"kick": _gain(kick)} if getattr(deck, "stems_ready", False) and kick is not None else {}
    if not extended or not deck.path:
        return {}
    # These are deck controls. If VirtualDJ resets them at load it emits the changed amounts;
    # it need not resend the identical values when the mixer keeps its settings on the new song.
    return {name: _gain(amount) for name, amount in deck.effective_stems.items()}


def beat_availability(deck: Deck) -> float | None:
    """Rhythmic contribution is weaker on hats alone. Old Kick-only telemetry stays in the old mixer path."""
    levels = stem_availability(deck)
    if "kick" in levels and "hihat" in levels:
        return max(levels["kick"], 0.6 * levels["hihat"])
    return levels.get("rhythm")


def stem_mix(deck: Deck) -> str | None:
    """Classify what remains using measured components, without guessing from which pad was pressed."""
    levels = stem_availability(deck)
    if not all(name in levels for name in STEM_CONTROLS[:-1]):
        return None
    beat = max(levels["kick"], levels["hihat"]) > 0.05
    instruments = max(levels["bass"], levels["instru"]) > 0.05
    vocal = levels["vocal"] > 0.05
    if beat:
        return ("full" if vocal else "instrumental") if instruments else ("mixed" if vocal else "beat")
    if instruments:
        return "mixed" if vocal else "instru"
    return "acap" if vocal else "silent"


def _mixer_knob(value: int) -> float:
    return 0.5 if value in (63, 64) else value / 127


@dataclass
class DeckFeed:
    decks: dict[int, Deck] = field(default_factory=lambda: {1: Deck(), 2: Deck()})
    cc: dict[int, int] = field(default_factory=dict)
    crossfader: float | None = None  # 0..1; None: VirtualDJ has not said

    @property
    def faders_known(self) -> bool:
        return self.crossfader is not None or any(d.fader is not None for d in self.decks.values())

    def loudness(self, number: int) -> float:
        """0..1: how open the deck's way out is, its fader times the crossfader (which is fully open for both
        decks at its centre, and closes the far one from there on)."""
        x = 0.5 if self.crossfader is None else self.crossfader
        fader = self.decks[number].fader
        return (1.0 if fader is None else fader) * min(1.0, 2 * (1 - x) if number == 1 else 2 * x)

    def _value(self, first: int, parts: int) -> int | None:
        values = [self.cc.get(first + i) for i in range(parts)]
        if any(v is None for v in values):
            return None
        return sum(v << (7 * i) for i, v in enumerate(values))

    def short(self, status: int, data1: int, data2: int, t: float) -> None:
        kind = status & 0xF0
        if kind == 0xB0 and data1 == CROSSFADER:
            self.crossfader = data2 / 127 if data2 not in (63, 64) else 0.5      # 0..127 has no exact centre
            return
        if kind == 0xB0 and data1 in FILTER_SWITCH:
            self.decks[FILTER_SWITCH[data1]].filter_enabled = data2 > 0
            return
        if kind == 0xB0 and data1 >= 0x70:
            for number, base in EFFECTIVE_STEM_BASES.items():
                if 0 <= data1 - base < len(STEM_CONTROLS):
                    key, deck = STEM_CONTROLS[data1 - base], self.decks[number]
                    deck.effective_stems[key] = _mixer_knob(data2)
                    return
        for number, base in EXTENDED_MIXER_BASES.items():
            deck = self.decks[number]
            offset = data1 - base
            if kind == 0xB0 and 0 <= offset < len(EXTENDED_MIXER):
                deck.mixer[EXTENDED_MIXER[offset]] = _mixer_knob(data2)
                return
            if kind == 0xB0 and offset == EXTENDED_READY_OFFSET:
                deck.extended_stems_ready = data2 > 0
                return
        for number, base in BASES.items():
            deck = self.decks[number]
            if kind == 0xB0 and base + 10 <= data1 < base + 16:
                deck.mixer[MIXER_CONTROLS[data1 - base - 10]] = _mixer_knob(data2)
                return
            if kind in (0x80, 0x90) and data1 == base + 2:
                deck.stems_ready = kind == 0x90 and data2 > 0
                return
            if kind == 0xB0 and base <= data1 < base + 10:
                self.cc[data1] = data2
                # VirtualDJ sends the highest part first, so a value is whole when its lowest part arrives
                if data1 == base:
                    deck.time_ms, deck.time_at = self._value(base, 3), t
                elif data1 == base + 3:
                    deck.time_pitched_ms = self._value(base + 3, 3)
                elif data1 == base + 6:
                    bpm = self._value(base + 6, 2)
                    deck.bpm = bpm / 100 if bpm is not None else None
                if data1 == base + 8:
                    deck.position = data2 / 127
                elif data1 == base + 9:
                    deck.fader = data2 / 127
                deck.updated = t
            elif kind in (0x80, 0x90) and data1 in (base, base + 1):
                on = kind == 0x90 and data2 > 0
                if data1 == base:
                    deck.playing = on
                else:
                    deck.audible = on
                deck.updated = t

    def sysex(self, data: bytes, t: float) -> None:
        if len(data) < 4 or data[0] != 0xF0 or data[1] != 0x7D or data[-1] != 0xF7:
            return
        if len(data) >= 5 and (deck := self.decks.get(data[2])):
            deck.path = data[3:-1].decode("ascii", "replace").rstrip() or None
            deck.updated = t
        elif len(data) <= FILTER_LABEL_SIZE + 4 and (deck := self.decks.get(data[2] - FILTER_LABEL_OFFSET)):
            deck.filter_fx = data[3:-1].decode("ascii", "replace").strip(" \x00")


# ---------------------------------------------------------------- Windows MIDI input (winmm)

def open_input(port_name: str, on_short, on_sysex):
    """Open a MIDI input by name; returns a close() function. Callbacks get (…, t_seconds)."""
    import ctypes
    from ctypes import wintypes

    winmm = ctypes.WinDLL("winmm")

    class MIDIINCAPSW(ctypes.Structure):
        _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                    ("szPname", wintypes.WCHAR * 32), ("dwSupport", wintypes.DWORD)]

    class MIDIHDR(ctypes.Structure):
        pass

    MIDIHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                        ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                        ("dwFlags", wintypes.DWORD), ("lpNext", ctypes.POINTER(MIDIHDR)),
                        ("reserved", ctypes.c_size_t), ("dwOffset", wintypes.DWORD),
                        ("dwReserved", ctypes.c_size_t * 8)]

    index = None
    for i in range(winmm.midiInGetNumDevs()):
        caps = MIDIINCAPSW()
        winmm.midiInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps))
        if caps.szPname == port_name:
            index = i
    if index is None:
        raise SystemExit(f"nie ma portu MIDI „{port_name}” — dodaj go w loopMIDI")

    MIM_DATA, MIM_LONGDATA = 0x3C3, 0x3C4
    long_queue: queue.Queue = queue.Queue()
    proto = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)

    def callback(_handle, message, _user, param1, _param2):
        now = time.monotonic()
        if message == MIM_DATA:
            on_short(param1 & 0xFF, (param1 >> 8) & 0xFF, (param1 >> 16) & 0xFF, now)
        elif message == MIM_LONGDATA:
            long_queue.put((param1, now))

    handle = wintypes.HANDLE()
    cb = proto(callback)
    if winmm.midiInOpen(ctypes.byref(handle), index, cb, 0, 0x30000) != 0:   # CALLBACK_FUNCTION
        raise SystemExit(f"nie mogę otworzyć portu „{port_name}” (zajęty przez inny program?)")

    headers, buffers = [], []
    for _ in range(8):
        buffer = ctypes.create_string_buffer(512)
        header = MIDIHDR(lpData=ctypes.cast(buffer, ctypes.c_void_p), dwBufferLength=512)
        winmm.midiInPrepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header))
        winmm.midiInAddBuffer(handle, ctypes.byref(header), ctypes.sizeof(header))
        headers.append(header)
        buffers.append(buffer)
    by_address = {ctypes.addressof(h): (h, b) for h, b in zip(headers, buffers)}
    running = True

    def recycle():
        while running:
            try:
                address, now = long_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            header, buffer = by_address[address]
            data = bytes(buffer.raw[:header.dwBytesRecorded])
            if data and running:
                on_sysex(data, now)
                winmm.midiInAddBuffer(handle, ctypes.byref(header), ctypes.sizeof(header))

    worker = threading.Thread(target=recycle, daemon=True)
    worker.start()
    winmm.midiInStart(handle)

    def close():
        nonlocal running
        running = False
        winmm.midiInStop(handle)
        winmm.midiInReset(handle)
        for header in headers:
            winmm.midiInUnprepareHeader(handle, ctypes.byref(header), ctypes.sizeof(header))
        winmm.midiInClose(handle)
        _keep = cb  # noqa: F841 — keep the callback alive until here

    return close


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Podgląd tego, co VirtualDJ wysyła przez MIDI")
    parser.add_argument("--port", default="VDJ2Lightshow")
    parser.add_argument("--seconds", type=float, default=0, help="0 = do Ctrl+C")
    args = parser.parse_args(argv)
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    feed, lock = DeckFeed(), threading.Lock()
    rates: collections.Counter = collections.Counter()
    log: list[str] = []
    start = time.monotonic()

    def on_short(status, d1, d2, t):
        with lock:
            feed.short(status, d1, d2, t)
            rates[(status & 0xF0, d1)] += 1
            if len(log) < 20000:
                log.append(f"{t - start:9.3f} {status:02X} {d1:02X} {d2:02X}")

    def on_sysex(data, t):
        with lock:
            feed.sysex(data, t)
            log.append(f"{t - start:9.3f} SYSEX {data[:3].hex()} {data[3:-1].decode('ascii', 'replace').rstrip()}")

    close = open_input(args.port, on_short, on_sysex)
    print(f"Słucham portu {args.port}. Ctrl+C kończy.", flush=True)
    try:
        while not args.seconds or time.monotonic() - start < args.seconds:
            time.sleep(0.5)
            with lock:
                for number, d in feed.decks.items():
                    t = f"{d.time_ms / 1000:7.3f}s" if d.time_ms is not None else "   —   "
                    print(f"deck {number}: {t} bpm {d.bpm or '—'} pos {d.position if d.position is None else round(d.position, 3)} "
                          f"{'GRA' if d.playing else 'stop'} {'na antenie' if d.audible else ''} "
                          f"fader {'—' if d.fader is None else round(d.fader, 2)} {d.path or ''}", flush=True)
                print(f"crossfader {'—' if feed.crossfader is None else round(feed.crossfader, 2)}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        close()
        elapsed = time.monotonic() - start
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        summary = [f"{kind:02X} {num:02X}: {count / elapsed:.1f}/s" for (kind, num), count in sorted(rates.items())]
        (LOG_DIR / f"vdj-feed-{stamp}.log").write_text("\n".join(summary + ["---"] + log) + "\n", encoding="utf-8")
        print("Częstotliwość wiadomości:", "; ".join(summary))


if __name__ == "__main__":
    main()
