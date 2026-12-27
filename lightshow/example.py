"""The example track: music computed here, note by note, so the program has something to play without anybody's recordings.

It is made at the first start (about two seconds) into `dane/przyklad`, together with a tiny database in VirtualDJ's
format, so that the editor's library, the beat grid and the sound picture work with it as with any other track. Its show
is not a file: the program makes it for the lamps of the settings, as it does for every track.
"""

from __future__ import annotations

from pathlib import Path
import wave
from xml.sax.saxutils import quoteattr

from .analysis import Section
from .grid import Grid
from .settings import DATA
from .vdj_db import _norm

FOLDER = DATA / "przyklad"
AUDIO, DATABASE = FOLDER / "Lighting Director - Przyklad.wav", FOLDER / "database.xml"
GRID, RATE = Grid(bpm=128.0, first_beat=0.0), 44100
PARTS = [("intro", 1, 9), ("groove", 9, 17), ("break", 17, 25), ("build", 25, 33), ("drop", 33, 49),
         ("break", 49, 57), ("build", 57, 65), ("drop", 65, 81), ("outro", 81, 89)]
LENGTH_S = GRID.seconds_at(PARTS[-1][2])
CHORDS = ((57, 60, 64), (53, 57, 60), (48, 55, 64), (55, 59, 62))        # one a bar, round and round
STYLE = "bigroom"


def sections() -> list[Section]:
    return [Section(kind, a, b, 1.0, "manual") for kind, a, b in PARTS]


def sound():
    """The whole track, mono, -1..1."""
    import numpy as np
    beat = 60 / GRID.bpm
    out, rng = np.zeros(int(LENGTH_S * RATE) + 1, dtype="float32"), np.random.default_rng(7)
    pitch = lambda note: 440 * 2 ** ((note - 69) / 12)

    def put(at: float, piece, level: float) -> None:
        i = int(at * RATE)
        piece = piece[:max(0, out.size - i)]
        out[i:i + piece.size] += (level * piece).astype("float32")

    def time(seconds: float):
        return np.arange(int(seconds * RATE)) / RATE

    def tone(note: float, seconds: float, partials: int, fall: float = 0.0):
        t = time(seconds)
        body = sum(np.sin(2 * np.pi * pitch(note) * k * t) / k for k in range(1, partials + 1))
        return body * np.minimum(1, t / 0.005) * np.minimum(1, (seconds - t) / 0.02) * np.exp(-fall * t)
    t = time(0.3)
    kick = np.sin(2 * np.pi * (45 * t + 110 * (1 - np.exp(-30 * t)) / 30)) * np.exp(-9 * t)
    t = time(0.05)
    hat = np.diff(rng.normal(size=t.size + 1)) * np.exp(-90 * t)
    t = time(0.18)
    clap = np.diff(rng.normal(size=t.size + 1)) * np.exp(-22 * t)

    for kind, first, last in PARTS:
        full, quiet = kind in ("groove", "drop"), kind in ("break", "build")
        for bar in range(first, last):
            start, chord, done = GRID.seconds_at(bar), CHORDS[(bar - 1) % 4], (bar - first) / (last - first)
            for step in range(4):
                at = start + step * beat
                if not quiet or kind == "build" and done >= 0.5 and bar < last - 1:
                    put(at, kick, 0.2 if quiet else 0.75)
                if kind != "break":
                    put(at + beat / 2, hat, 0.12 if full else 0.07)
                if full and step % 2:
                    put(at, clap, 0.12)
                if full or kind == "outro" and bar < last - 4:
                    for half in (0.5, 0.75):                         # the bass between the kicks
                        put(at + half * beat, tone(chord[0] - 24, beat * 0.24, 4, 2), 0.30)
                if kind == "drop":
                    for q in range(4):                               # the tune
                        note = (*chord, chord[0] + 12)[(step * 3 + q * 2 + bar) % 4] + 12
                        put(at + q * beat / 4, tone(note, beat * 0.22, 5, 6), 0.11)
            swell = 0.035 if kind in ("intro", "outro") else 0.06 if quiet else 0.03
            for note in chord:
                put(start, tone(note, 4 * beat, 3), swell)
        if kind == "build":                                          # a rush of air that grows, and a roll of claps
            seconds = GRID.seconds_at(last) - GRID.seconds_at(first)
            air = np.diff(rng.normal(size=time(seconds).size + 1))
            put(GRID.seconds_at(first), air * np.linspace(0, 1, air.size) ** 2, 0.10)
            for n in range(24):
                put(GRID.seconds_at(last - 2) + n * beat / 4, clap, 0.03 + 0.006 * n)
    return np.tanh(1.1 * out) * 0.8


def make(say=print) -> Path:
    """The track and its database, unless they are there already."""
    if not AUDIO.is_file():
        say("Składam przykładowy utwór (kilka sekund, tylko za pierwszym razem)...")
        FOLDER.mkdir(parents=True, exist_ok=True)
        part = AUDIO.with_suffix(".tmp")
        with wave.open(str(part), "wb") as file:
            file.setnchannels(1), file.setsampwidth(2), file.setframerate(RATE)
            file.writeframes((sound() * 32767).astype("<i2").tobytes())
        part.replace(AUDIO)
    text = ('<?xml version="1.0" encoding="UTF-8"?>\n<VirtualDJ_Database Version="2024">\n'
            f' <Song FilePath={quoteattr(str(AUDIO))} FileSize="{AUDIO.stat().st_size}">\n'
            '  <Tags Author="Lighting Director" Title="Przykład" Genre="House" />\n'
            f'  <Infos SongLength="{LENGTH_S:.3f}" />\n  <Scan Bpm="{60 / GRID.bpm:.6f}" />\n'
            f'  <Poi Pos="{GRID.first_beat:.3f}" Type="beatgrid" />\n </Song>\n</VirtualDJ_Database>\n')
    if not DATABASE.is_file() or DATABASE.read_text(encoding="utf-8") != text:       # the folder may have been moved
        DATABASE.write_text(text, encoding="utf-8")
    return AUDIO


def listen(live) -> None:
    """The example as the program itself plays it: the track is listened to first (about a second, once), then its show is
    made the way every track's is, so that the simulator's page and the editor show the same."""
    from .audio import compute_energy
    from .beats import load as load_beats
    track = live.tracks.get(_norm(str(AUDIO)))
    if track is None:
        return
    compute_energy(live.analysis_dir, track)
    load_beats(live.analysis_dir, track.path, track.grid, make=True)
    made = live._track_show(track.path)
    if made is not None:
        made.track.setdefault("length_s", round(LENGTH_S, 3))
        live.show = made


def show(rig, bank: dict):
    """Its show for these lamps, without listening to it."""
    from .generate import generate
    made = generate(str(AUDIO), sections(), GRID, rig, bank, STYLE)
    made.track["length_s"] = round(LENGTH_S, 3)
    return made
