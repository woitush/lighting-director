"""Show + time -> fixture states -> 512 DMX values. Pure: no state between calls."""

from __future__ import annotations

import copy

from . import curve
from .effects import EFFECTS, HEADS, PARS, Ctx, FixtureState
from .rig import Rig, head_of, head_pan_tilt
from .mixer import GROUPS, strobe_hz
from .optics import darken, gobo_value, laser_only
from .show import LAYERS, Show, own_strobe

STROBE_ON_FRACTION = 0.35
FLASH_MIN_S = 0.028           # a little over one frame of the lamps (40 a second): a thinner flash could fall between two
WHEEL_RGB = {
    "white": (1, 1, 1), "red": (1, 0, 0), "cyan": (0, 1, 1), "orange": (1, 0.5, 0),
    "blue": (0, 0, 1), "yellow": (1, 1, 0), "green": (0, 1, 0), "magenta": (1, 0, 1),
}


def render(show: Show, rig: Rig, seconds: float, extra=(), mix: dict | None = None, clock: float | None = None,
           *, trace: tuple[str, list[dict]] | None = None) -> dict[str, FixtureState]:
    """`extra`: items that are on right now whatever their bars (the editor's key audition), over the show.
    `mix`: the live mixer (Występ): auto / manual faders, motion_bar, move_size (see lightshow.mixer).
    `clock`: the time the strobes flash by; None: the track's."""
    mix = mix or {}
    beat_of_strobe = seconds if clock is None else clock       # real time: a deck running faster does not strobe faster
    offset = mix.get("motion_offset") or 0.0          # seconds the movement is ahead of the music (mixer)
    motion = {"motion_bar": show.grid.bar_at(seconds + offset) if offset else None,
              "motion_size": mix.get("move_size", 1.0), "seconds_per_bar": show.grid.seconds_per_bar}
    rate = mix.get("strobe_rate", 1.0)
    gains = {"auto": mix.get("auto", 1.0), "reczne": mix.get("manual", 1.0)}
    gamma = contrast_gamma(show.track)
    layered = gains["auto"] != 1.0 or gains["reczne"] != 1.0
    owner: dict[str, str] = {}                   # which layer gave each lamp its light last
    bar = show.grid.bar_at(seconds)
    frame = {key: FixtureState() for key in rig.fixtures}
    # Blackout is a master switch (like SoundSwitch's): it always applies last.
    active, dark_before = [], set()
    for index, item in enumerate(show.items):
        if (mix.get("allow_laser_only", True) and item.effect == "laser" and item.params.get("laser_only") is True
                and (lead := item.params.get("dark_lead", 0)) in (1, 2, 4)
                and 0 < (item.start_bar - bar) * show.grid.seconds_per_bar <= lead and not _muted(show, item)):
            dark_before.add(item.params["laser"])
        if (item.effect != "home" and (item.start_bar <= bar or bar < 1.0 and _leads_in(item))
                and bar < _end(item, show.grid) and not _muted(show, item)):
            active.append((item.effect == "blackout", LAYERS.index(item.layer), item.start_bar, index, item))
    ordered = [row[-1] for row in sorted(active, key=lambda row: row[:4])]
    extra = list(extra)
    ordered = ([i for i in ordered if i.effect != "blackout"] + [i for i in extra if i.effect != "blackout"]
               + [i for i in ordered if i.effect == "blackout"] + [i for i in extra if i.effect == "blackout"])
    if any(i.effect == "stage_scene" for i in ordered):
        ordered.sort(key=lambda i: 3 if i.effect == "blackout" else 2 if i.layer != "auto" else i.effect == "stage_scene")
    scopes = {}
    if any("director_scope" in item.params for item in ordered):
        from .director import scope_at
        scopes = {id(item): scope_at(item, max(1.0, bar)) for item in ordered
                  if "director_scope" in item.params}
        ordered = [item for item in ordered if id(item) not in scopes or scopes[id(item)]]
    # "Jasność" blocks light nothing themselves: they scale what the others gave, after all of them.
    fades = [i for i in ordered if i.effect == "fade"]
    if fades:
        ordered = [i for i in ordered if i.effect != "fade"]
    curves: dict[str, float] = {}                # lamp -> how strong the colour or movement block on it is now
    curved = any(i.params.get("curve") and i.effect in ("palette", "move") for i in ordered)
    bright: set[str] = set()                     # lamps your own flash (key Z, X, C) lit last: they stay at full
    # "Solo mój": a recorded block marked solo (or every recorded block while the automation is muted) owns its
    # lamps outright: the automation does not touch them meanwhile, and the block gives their light (its gain).
    solo = [i for i in ordered if _solo(show, i)]
    shut = set().union(*(_touched(i, rig, bar) for i in solo)) if solo else set()
    shut_done = not shut
    heard = (isinstance(show.track, dict) and bool(show.track.get("sense"))
             and not show.track.get("auto_mute") and mix.get("beat_accents", True))
    beat_gain = mix.get("beat_gain", 1.0)
    accent_gain = mix.get("accent_gain")

    def observe(label, layer, effect, apply, start=None):
        key, rows = trace
        fields = ("intensity", "color", "target", "strobe_hz", "uv", "look", "gobo")
        before = {name: getattr(frame[key], name) for name in fields}
        apply()
        changes = {name: [before[name], getattr(frame[key], name)] for name in fields
                   if before[name] != getattr(frame[key], name)}
        if changes:
            rows.append({"label": label, "layer": layer, "effect": effect, "start": start, "changes": changes})

    def hits():                                  # what the automation hears in the music, over its own light only
        from .beats import strike
        from .mystyle import in_burst
        loops = [i for i in reversed(ordered) if i.layer == "auto" and i.effect == "autoloop"]
        track = show.track
        if beat_gain != 1.0:
            track = track | {"sense": track["sense"] * beat_gain}
        if track.get("director_home_sections"):
            sections = next((sections for windows, sections in reversed(track.get("director_beat_sections", ()))
                             if any(start <= bar < end for start, end in windows)), track["director_home_sections"])
            track = track | {"sections": sections}

        def busy(loop):
            phrase = loop.params["loop"].get("phrase") if loop else None
            return bool(phrase) and in_burst(phrase, bar - loop.start_bar, show.grid.seconds_per_bar)

        if not scopes:
            lit = strike(track, frame, bar, show.grid.seconds_per_bar, busy(loops[0] if loops else None), accent_gain=accent_gain)
        else:
            busy_keys = {key for key in frame if busy(next(
                (item for item in loops if id(item) not in scopes or key in scopes[id(item)]), None))}
            quiet_frame = copy.deepcopy(frame) if busy_keys else None
            lit = strike(track, frame, bar, show.grid.seconds_per_bar, accent_gain=accent_gain)
            if quiet_frame is not None:
                # The silence detector still applies when a learned phrase supplies its own accents.
                strike(track, quiet_frame, bar, show.grid.seconds_per_bar, True)
                for key in busy_keys:
                    frame[key] = quiet_frame[key]
                lit -= busy_keys
        for key in lit:
            owner[key] = "auto"
    for item in ordered:
        if heard and (item.layer != "auto" or item.effect in ("blackout", "stage_scene")):
            heard = False
            if trace:
                observe("Akcent z analizy rytmu", "auto", "sense", hits)
            else:
                hits()
        if not shut_done and item.layer != "auto" and item.effect != "blackout":
            for key in shut:                          # the automation's part is over: its traces leave these lamps
                if trace and trace[0] == key:
                    observe("Ręczny blok przejmuje lampę", "reczne", "solo",
                            lambda: frame.__setitem__(key, FixtureState()))
                else:
                    frame[key] = FixtureState()
            shut_done = True
        lit = {key: state.intensity for key, state in frame.items()} if layered or fades or curved else None
        scope = scopes.get(id(item))
        if trace:
            label = (item.params.get("label") or item.params.get("fragment") or item.params.get("lane")
                     or item.params.get("loop", {}).get("name") or item.effect)
            observe(label, item.layer, item.effect, lambda: _apply(item, show, rig, frame, bar, motion, scope, accent_gain),
                    item.start_bar)
        else:
            _apply(item, show, rig, frame, bar, motion, scope, accent_gain)
        if item.layer == "auto" and item.effect == "autoloop" and gamma != 1.0:
            quiet = _quiet(show.track, item, gamma)
            for key, state in frame.items():          # contrast: full stays full, the quieter it is the darker it gets
                if scope is not None and key not in scope:
                    continue
                level = max(0.0, state.intensity) ** gamma * quiet
                if trace and trace[0] == key:
                    observe("Kontrast automatu", "auto", "contrast", lambda: setattr(state, "intensity", level))
                else:
                    state.intensity = level
        if lit is not None:
            layer = "auto" if item.layer == "auto" else "reczne"
            same = _lights(item, rig, bar) if layered and not item.params.get("only") else set()  # as bright as before, yet its own
            if scope is not None:
                same &= scope
            for key, state in frame.items():
                if state.intensity != lit[key] or key in same:
                    owner[key] = layer
                    bright.discard(key)
            if (fades or curved) and layer == "reczne" and item.effect in ("hit", "strobe"):
                bright.update(item.params["fixtures"])
        if curved and item.effect in ("palette", "move"):      # a later block of the same lamps takes over
            strength = curve.level(item, bar)
            affected = _curve_lamps(item)
            if scope is not None:
                affected = (key for key in affected if key in scope)
            curves |= dict.fromkeys(affected, 1.0 if strength is None else strength)
    if heard:
        if trace:
            observe("Akcent z analizy rytmu", "auto", "sense", hits)
        else:
            hits()
    if not shut_done:
        for key in shut:
            if trace and trace[0] == key:
                observe("Ręczny blok przejmuje lampę", "reczne", "solo",
                        lambda: frame.__setitem__(key, FixtureState()))
            else:
                frame[key] = FixtureState()
    if layered:
        for key, layer in owner.items():
            level = frame[key].intensity * gains[layer]
            if trace and trace[0] == key:
                observe("Mikser", layer, "mix", lambda: setattr(frame[key], "intensity", level))
            else:
                frame[key].intensity = level
    for label, levels in (("Krzywa siły bloku", curves), ("Ścieżka Jasność", _fade_levels(fades, bar, scopes))):
        for key, level in levels.items():
            if key not in bright:
                result = frame[key].intensity * level
                if trace and trace[0] == key:
                    observe(label, "reczne", "gain", lambda: setattr(frame[key], "intensity", result))
                else:
                    frame[key].intensity = result
    for key, state in frame.items():
        if state.strobe_hz <= 0:
            continue
        if not rig.allow["strobe"]:                   # not allowed in the settings: lit, without a blink
            state.strobe_hz, state.own_strobe = 0.0, False
            continue
        state.strobe_hz = strobe_hz(state.strobe_hz, rate)
        if (beat_of_strobe * state.strobe_hz) % 1.0 >= STROBE_ON_FRACTION:
            if trace and trace[0] == key:
                observe("Ciemna faza stroboskopu", None, "strobe_phase", lambda: setattr(state, "intensity", 0.0))
            else:
                state.intensity = 0.0
    if mix.get("allow_laser_only", True):
        for key in dark_before & frame.keys():
            if not frame[key].laser_only:
                frame[key].intensity = 0.0
                frame[key].laser_only = True
    if mix.get("allow_laser_only", True) and laser_only(frame):
        if trace and rig.fixtures[trace[0]].kind != "laser":
            observe("Tylko lasery", None, "laser_only", lambda: darken(frame, rig, keep_lasers=True))
        else:
            darken(frame, rig, keep_lasers=True)
    return frame


# The user's own patterns ("mój") were made of whole shows: they do not know which part of a track they play in, so a
# break came out as bright as a drop. This is how bright they are in each part at the usual contrast.
PHRASE_LEVEL = {"intro": 0.7, "groove": 0.85, "break": 0.5, "build": 0.9, "drop": 1.0, "outro": 0.6}


def _quiet(track, item, gamma: float) -> float:
    if not item.params["loop"].get("phrase") or not isinstance(track, dict):
        return 1.0
    middle = (item.start_bar + item.end_bar) / 2
    kind = item.params.get("director_kind") or next(
        (s["kind"] for s in track.get("sections") or [] if s["start_bar"] <= middle < s["end_bar"]), "drop")
    return PHRASE_LEVEL.get(kind, 1.0) ** ((gamma - 1.0) / CONTRAST)


CONTRAST = 0.5                               # what a show has when nobody moved the slider


def contrast_gamma(track) -> float:
    """The exponent over the automation's brightness: 1 = as its patterns say, 2 = twice as steep."""
    value = track.get("contrast") if isinstance(track, dict) else None
    return 1.0 + (CONTRAST if value is None else float(value))


def _end(item, grid) -> float:
    """Where a block ends; a flash thinner than one frame of the lamps lasts that one frame, so it always shows."""
    if item.effect in ("hit", "strobe", "blackout"):
        return max(item.end_bar, item.start_bar + FLASH_MIN_S / grid.seconds_per_bar)
    return item.end_bar


LEAD_IN = ("autoloop", "fragment", "palette", "circle", "move")


def _leads_in(item) -> bool:
    """The music may start long before bar 1 (a beat grid that begins late): what plays at bar 1 plays there already.
    Accents (hits, strobes, lasers) and brightness blocks wait for their bar."""
    return item.start_bar <= 1.0 and item.effect in LEAD_IN


def _fade_levels(fades, bar: float, scopes=None) -> dict[str, float]:
    """Lamp -> brightness (0..1) of the "Jasność" blocks at this bar: straight from `from` at the block's start to
    `to` at its end. Of two on the same lamp the later start wins (the order they come in)."""
    levels: dict[str, float] = {}
    for item in fades:
        level = fade_level(item, bar)
        for group in item.params["groups"]:
            keys = GROUPS.get(group, ())
            scope = (scopes or {}).get(id(item))
            if scope is not None:
                keys = (key for key in keys if key in scope)
            levels.update(dict.fromkeys(keys, level))
    return levels


def fade_level(item, bar: float) -> float:
    level = curve.level(item, bar)
    if level is None:
        a, b = item.params["from"], item.params["to"]
        level = a + (b - a) * (bar - item.start_bar) / (item.end_bar - item.start_bar)
    return min(1.0, max(0.0, level))


def fades_home(item) -> bool:
    """Does this "Jasność" block dim the home lamps too? One over the whole stage does, unless they were taken off it."""
    groups = item.params["groups"]
    return "home" in groups or item.params.get("home") is not False and all(g in groups for g in GROUPS)


def _curve_lamps(item) -> tuple:
    if item.effect == "move":
        return HEADS
    return {"heads": HEADS, "pars": PARS}.get(item.params.get("target", "all"), (*PARS, *HEADS))


def _apply(item, show: Show, rig: Rig, frame: dict, bar: float, motion: dict, scope: set | None = None, accent_gain=None) -> None:
    """One item over the frame (a recorded pass may own only some parameters; a solo one also the light)."""
    if scope is not None:
        scratch = copy.deepcopy(frame)
        _apply(item, show, rig, scratch, bar, motion, accent_gain=accent_gain)
        for key in scope & frame.keys():
            frame[key] = scratch[key]
        return
    only = item.params.get("only")
    own = _solo(show, item)
    pattern = item.params.get("gobo")
    patterned = item.params["heads"] if item.effect == "spot" else HEADS
    if not only:
        params, strength = item.params, curve.level(item, bar)
        if strength is not None and item.effect in ("hit", "strobe", "uv"):
            params = params | {"level": params.get("level", 1.0) * strength}
        if (item.effect == "strobe" and (params.get("timing") == "music"
                or "timing" not in params and item.layer == "auto" and show.track.get("auto_strobe_music"))):
            from .beats import strobe_pulse
            gains = accent_gain if item.layer == "auto" else None
            if strobe_pulse(show.track, bar, show.grid.seconds_per_bar, since_bar=item.start_bar, gains=gains):
                EFFECTS["hit"](Ctx(rig, frame, params, bar, item))
            else:
                # The programmed strobe occupies the same fixtures between two hits.
                EFFECTS["hit"](Ctx(rig, frame, params | {"level": 0.0}, bar, item))
            for key in params["fixtures"]:
                frame[key].music_strobe = True
                frame[key].own_strobe = item.layer != "auto" and own_strobe(item)
            return
        EFFECTS[item.effect](Ctx(rig, frame, params, bar, item, **motion))
        if pattern is not None and item.effect in ("move", "circle", "spot"):
            for key in patterned:
                frame[key].gobo = pattern
        return
    if own:
        only = [*only, "intensity"]
    # A recorded pass that owns only some parameters (colour, position...): the rest stays as it was.
    before = copy.deepcopy(frame)
    scratch = copy.deepcopy(frame)
    EFFECTS[item.effect](Ctx(rig, scratch, item.params, bar, item, **motion))
    gain = _gain(item) if own else 1.0
    for key, state in scratch.items():
        if state != before[key]:
            for attr in only:
                setattr(frame[key], attr, getattr(state, attr) * gain if attr == "intensity" else getattr(state, attr))
    if pattern is not None and item.effect in ("move", "circle", "spot"):
        for key in patterned:
            frame[key].gobo = pattern


def _solo(show: Show, item) -> bool:
    """A recorded colour or movement block that owns its lamps: marked solo, or the automation is muted (Manual)."""
    if item.layer != "reczne" or not item.params.get("only"):
        return False
    track = show.track if isinstance(show.track, dict) else {}
    return bool(item.params.get("solo") or track.get("auto_mute"))


def _gain(item) -> float:
    try:
        return min(1.0, max(0.0, float(item.params.get("gain", 1.0))))
    except (TypeError, ValueError):
        return 1.0


def _touched(item, rig: Rig, bar: float) -> set[str]:
    """The lamps a block works on (whatever they show now): its effect run on dark lamps, what changed."""
    if item.effect == "stage_scene":
        return {key for key, f in rig.fixtures.items() if f.kind in ("par", "par_uv", "head", "cob")}
    blank = {key: FixtureState() for key in rig.fixtures}
    scratch = copy.deepcopy(blank)
    EFFECTS[item.effect](Ctx(rig, scratch, item.params, bar, item))
    return {key for key, state in scratch.items() if state != blank[key]}


def _lights(item, rig: Rig, bar: float) -> set[str]:
    """The lamps a block lights by itself, on dark ones."""
    scratch = {key: FixtureState() for key in rig.fixtures}
    EFFECTS[item.effect](Ctx(rig, scratch, item.params, bar, item))
    return {key for key, state in scratch.items() if state.intensity > 0}


def _muted(show: Show, item) -> bool:
    """Editor lanes: the auto layer can be muted; recorded lanes can be muted or soloed."""
    track = show.track if isinstance(show.track, dict) else {}
    if item.layer == "auto":
        return bool(track.get("auto_mute"))
    lane = item.params.get("lane")
    if lane is None:
        return False
    lanes = {l["name"]: l for l in track.get("lanes", [])}
    solo = [name for name, l in lanes.items() if l.get("solo")]
    if solo and lane not in solo:
        return True
    return bool(lanes.get(lane, {}).get("mute"))


def _byte(value: float) -> int:
    return max(0, min(255, round(value * 255)))


def _nearest_wheel(rgb, wheel: dict[str, int]) -> int:
    name = min(wheel, key=lambda n: sum((a - b) ** 2 for a, b in zip(rgb, WHEEL_RGB[n])))
    return wheel[name]


def _approved_laser(cal: dict, key: str, look: str | None = None) -> dict | None:
    """The approved look of this name; without one (or when it is gone) the first approved look of this laser."""
    ours = [entry for entry in cal["lasers"]["approved"] if entry.get("laser") == key]
    return next((entry for entry in ours if look is not None and entry.get("name") == look), ours[0] if ours else None)


def to_dmx(frame: dict[str, FixtureState], rig: Rig, cal: dict, heads: dict | None = None) -> bytes:
    """One DMX frame. `heads` remembers where each head points between frames, so it never swings
    round to the same spot from the other side."""
    dmx = bytearray(512)

    def put(key: str, attr: str, value: int) -> None:
        if attr in rig.fixtures[key].channels:         # a simple lamp may not have it
            dmx[rig.address(key, attr) - 1] = value

    for key, state in frame.items():
        fixture = rig.fixtures[key]
        level = max(0.0, min(1.0, state.intensity))
        for channel, value in fixture.rest.items():
            dmx[fixture.start + channel - 2] = value
        if fixture.kind in ("par", "par_uv"):
            if "intensity" not in fixture.channels:        # no dimmer of its own: the colours carry the level
                for attr, value in zip(("red", "green", "blue"), state.color):
                    put(key, attr, _byte(value * level))
                if fixture.kind == "par_uv":
                    put(key, "uv", _byte(state.uv))
            elif fixture.kind == "par_uv" and state.uv > 0:
                # UV needs the master channel open; colour then carries the show's level.
                put(key, "intensity", fixture.level(1.0))
                put(key, "uv", _byte(state.uv))
                for attr, value in zip(("red", "green", "blue"), state.color):
                    put(key, attr, _byte(value * level))
            else:
                put(key, "intensity", fixture.level(level))
                for attr, value in zip(("red", "green", "blue"), state.color):
                    put(key, attr, _byte(value))
        elif fixture.kind == "head":
            target = state.target or (*rig.crowd_center(), 0.0)
            pan, tilt = head_pan_tilt(fixture, cal, target, heads.get(key) if heads else None, level > 0)
            if heads is not None:
                heads[key] = (pan, tilt)
            put(key, "pan", pan >> 8)
            put(key, "pan_fine", pan & 0xFF)
            put(key, "tilt", tilt >> 8)
            put(key, "tilt_fine", tilt & 0xFF)
            put(key, "dimmer", fixture.level(level))
            put(key, "shutter", head_of(cal, key)["shutter_open"] if level > 0 else 0)
            put(key, "color_wheel", _nearest_wheel(state.color, head_of(cal, key)["wheel"]))
            for attr, value in zip(("red", "green", "blue"), state.color):       # a head that mixes its colours
                put(key, attr, _byte(value))
            if "gobo" in fixture.channels and state.gobo is not None:
                gobo = gobo_value(cal, state.gobo)
                if gobo is not None:
                    put(key, "gobo", gobo)
        elif fixture.kind == "cob":
            put(key, "intensity", fixture.level(level))
            for attr in fixture.channels:
                if attr.startswith("cell"):          # a lamp whose halves have a channel each
                    put(key, attr, fixture.level(level))
            if "white" in fixture.channels:
                put(key, "white", 255 if level > 0 else 0)
        elif fixture.kind == "laser":
            preset = _approved_laser(cal, key, state.look) if rig.allow["lasers"] else None
            # The dark half of a blink. All channels at 0 would swing the beam away and back with every flash, so a real
            # laser keeps its aim and only its switch ("off_channel") goes to 0. Which channel that is has to be tried at
            # the lamps with the owner there; until then a blinking block shines steadily on the real one.
            off = preset.get("off_channel") if preset and state.dark_beat else None
            if state.dark_beat and cal["lasers"].get("simulator"):
                level = 0.0
            if preset and level > 0:
                for channel, value in preset["channels"].items():
                    dmx[fixture.start + int(channel) - 2] = 0 if off is not None and int(channel) == off else int(value)
        elif fixture.kind == "fog":
            fog = cal.get("fog", {})
            if rig.allow["fog"] and fog.get("verified") and level > 0:
                dmx[fixture.start + fog["channel"] - 2] = round(fog["on"] * level)     # how much smoke, too
    return bytes(dmx)
