"""Short display cues in the same bar domain as the stream's rhythm deck."""

from bisect import bisect_left
from functools import lru_cache

from .engine import _end, _muted

SCENE = ("head", "par", "par_uv", "cob")


@lru_cache(maxsize=32)
def _percussion(ref):
    return {kind: tuple(at for at, _ in ref.beats.get(kind, ())) for kind in ("kick", "clap", "hat")}


def accents(show, bar, bpm, *, manual=None):
    """Events around the playhead. Exact positions survive the SSE interval without moving to the beat grid."""
    from .beats import _Ref
    scale = bpm / 240
    low, high = bar - .15 * scale, bar + .33 * scale
    candidates = []
    authored, author_bar, author_bpm = manual if manual is not None else (show, bar, bpm)
    if authored is not None:
        author_scale = author_bpm / 240
        authored_low, authored_high = author_bar - .15 * author_scale, author_bar + .33 * author_scale
        for index, item in enumerate(authored.items):
            if (authored_low <= item.start_bar <= authored_high and item.effect in ("hit", "strobe", "laser")
                    and item.layer != "auto" and not _muted(authored, item)):
                at = (item.start_bar if author_bar == bar and author_bpm == bpm else
                      round(bar + (item.start_bar - author_bar) * bpm / author_bpm, 7))
                level = item.params.get("level", .8)
                strength = max(.22, min(.84, .85 * level)) if isinstance(level, (int, float)) else .68
                candidates.append((at, strength, f"manual-{index}-{item.start_bar:.5f}", "manual"))

    track = show.track if show is not None else {}
    beats = track.get("beats")
    if beats and not track.get("auto_mute"):
        positions = _percussion(_Ref(beats))
        for kind, floor, weight in (("kick", .33, .85), ("clap", .35, .72), ("hat", .63, .42)):
            times = positions[kind]
            i = bisect_left(times, low)
            for index in range(i, min(i + 12, len(times))):
                at = times[index]
                if at > high:
                    break
                strength = beats[kind][index][1]
                if strength >= floor:
                    candidates.append((at, strength * weight, f"{kind}-{index}", kind))
    candidates.sort()
    # Keep nearby hand-placed cues and percussion separate so EQ cannot mute a hand-placed cue.
    return [{"bar": at, "strength": round(power, 3), "id": slot, "kind": kind}
            for at, power, slot, kind in candidates[:10]]


def programmed_dark(show, rig, bar):
    """Whether an explicit cue asks the scene to go dark, even if a bright color would normally persist."""
    if show is None:
        return False
    from .director import scope_at
    from .beats import dark
    if not show.track.get("auto_mute") and dark(show.track, bar, show.grid.seconds_per_bar):
        return True
    fixture_keys = None
    for item in show.items:
        if item.effect != "blackout" and not (item.effect == "stage_scene" and item.params.get("pattern") == "dark"):
            continue
        if not (item.start_bar <= bar < _end(item, show.grid)) or _muted(show, item):
            continue
        scope = scope_at(item, bar)
        if scope is None:
            return True
        if fixture_keys is None:
            fixture_keys = {key for key, fixture in rig.fixtures.items() if fixture.kind in SCENE}
        if fixture_keys.issubset(scope):
            return True
    return False
