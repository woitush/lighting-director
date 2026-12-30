"""Where a track has its intro, breaks, build-ups, drops and outro, on its bar grid.

Step A (here): from VirtualDJ's own markers in database.xml ("Break n" / "End Break n").
The end of a break is where the energy comes back, so the next 16 bars are the drop
and the last bars of the break are the build-up. Markers are snapped to 4-bar phrases.
A track without markers gets intro / groove / outro only, with low confidence.

Your corrections live in a separate file (`<slug>.sections.json` in the analysis
folder) and always win over a new analysis.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata

from .settings import DATA

KINDS = ("intro", "groove", "build", "drop", "break", "outro")
ANALYSIS_DIR = DATA / "analysis"
INTRO_BARS = DROP_BARS = OUTRO_BARS = 16
PHRASE = 4
MARKER_CONFIDENCE, AUDIO_CONFIDENCE, PATTERN_CONFIDENCE = 0.7, 0.5, 0.3


@dataclass
class Section:
    kind: str
    start_bar: int
    end_bar: int                     # first bar after the section
    confidence: float = MARKER_CONFIDENCE
    source: str = "vdj"              # vdj | audio | pattern | manual


def _snap(bar: float) -> int:
    """Nearest bar that starts a 4-bar phrase (1, 5, 9, ...)."""
    return 1 + PHRASE * round((bar - 1) / PHRASE)


def sections_for(track) -> list[Section]:
    grid = track.grid
    end = max(PHRASE + 1, math.ceil(grid.bar_at(track.length_s) - 1e-6))      # first bar after the track
    breaks, last = [], 1
    for start_s, end_s in track.breaks:
        a = _snap(grid.bar_at(start_s))
        b = _snap(grid.bar_at(end_s)) if end_s is not None else a + 16
        a, b = max(a, last), min(b, end - PHRASE)
        if b - a >= PHRASE:
            breaks.append((a, b))
            last = b
    source = "vdj" if breaks else "pattern"
    confidence = MARKER_CONFIDENCE if breaks else PATTERN_CONFIDENCE
    out: list[Section] = []

    def add(kind, a, b):
        if b > a:
            out.append(Section(kind, a, b, confidence, source))

    # The outro is the last 16 bars on a phrase, but never earlier than the end of the last drop.
    outro = max(1, 1 + PHRASE * math.floor((end - OUTRO_BARS - 1) / PHRASE))
    if breaks:
        outro = max(outro, min(breaks[-1][1] + DROP_BARS, end))
    if end - outro < PHRASE:
        outro = end                                    # too short to be an outro: the last part runs to the end

    first_break = breaks[0][0] if breaks else outro
    add("intro", 1, min(1 + INTRO_BARS, first_break))
    add("groove", 1 + INTRO_BARS, first_break)
    for i, (a, b) in enumerate(breaks):
        length = b - a
        build = 8 if length >= 16 else 4 if length >= 8 else 0
        add("break", a, b - build)
        add("build", b - build, b)
        next_start = breaks[i + 1][0] if i + 1 < len(breaks) else outro
        drop_end = min(b + DROP_BARS, next_start)
        if next_start - drop_end < PHRASE:
            drop_end = next_start                     # no scrap of groove shorter than a phrase
        add("drop", b, drop_end)
        add("groove", drop_end, next_start)
    add("outro", outro, end)
    return out


def track_slug(path: str) -> str:
    """File-system name for a track: readable stem + short hash of the full path."""
    norm = path.replace("/", "\\").strip().lower()
    stem = re.split(r"[\\]", norm)[-1].rsplit(".", 1)[0]
    ascii_stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    readable = re.sub(r"[^a-z0-9]+", "-", ascii_stem).strip("-")[:50] or "track"
    return f"{readable}-{hashlib.sha1(norm.encode('utf-8')).hexdigest()[:6]}"


def _manual_path(folder: Path, track_path: str) -> Path:
    return Path(folder) / f"{track_slug(track_path)}.sections.json"


MAX_BARS, MAX_SECTIONS = 4096, 256


def check_sections(sections: list[Section]) -> None:
    """Sections must be known kinds, start at bar 1 or later, stay within MAX_BARS and not overlap."""
    if not sections or len(sections) > MAX_SECTIONS:
        raise ValueError(f"od 1 do {MAX_SECTIONS} sekcji")
    previous_end = 1
    for s in sorted(sections, key=lambda x: x.start_bar):
        if s.kind not in KINDS:
            raise ValueError(f"nieznana sekcja „{s.kind}”")
        if not (1 <= s.start_bar < s.end_bar <= MAX_BARS):
            raise ValueError(f"sekcja {s.kind} {s.start_bar}–{s.end_bar}: takty od 1 do {MAX_BARS}, koniec po początku")
        if s.start_bar < previous_end:
            raise ValueError(f"sekcja {s.kind} od taktu {s.start_bar} nachodzi na poprzednią")
        previous_end = s.end_bar


def save_manual(folder: Path, track_path: str, sections: list[Section]) -> None:
    check_sections(sections)
    from .show import patient
    target = _manual_path(folder, track_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {"track": track_path, "sections": [asdict(s) | {"source": "manual", "confidence": 1.0} for s in sections]}
    part = target.with_suffix(".tmp")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    patient(part.replace, target)


def load_sections(folder: Path, track_path: str, track, energy: dict | None = None) -> list[Section]:
    """Your sections, else VirtualDJ's markers, else breaks heard in the audio, else the plain pattern."""
    manual = _manual_path(folder, track_path)
    if manual.is_file():
        return [Section(**s) for s in json.loads(manual.read_text(encoding="utf-8"))["sections"]]
    found = sections_for(track)
    if energy is not None and found and found[0].source == "pattern":
        from .audio import audio_sections
        return audio_sections(track, energy) or found
    if energy is not None and any(end is None for _, end in track.breaks):
        return heard_sections(track, energy) or found
    return found


def heard_sections(track, energy: dict) -> list[Section] | None:
    """The parts as the bass tells them; None: no clear break is heard. Used where VirtualDJ marked the start of a break
    but not its end: on 128 breaks of the owner's library with a known end the bass found the drop to the bar 89 times,
    a guessed 16 bars 17 times (29.12.2026)."""
    from .audio import per_bar, sections_from_bass
    found = sections_from_bass(per_bar(energy, "low"))
    if not found:
        return None
    end = sections_for(track)[-1].end_bar
    kept = [s for s in found if s.start_bar < end]
    kept[-1].end_bar = end
    return kept
