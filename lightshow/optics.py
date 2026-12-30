"""Names shown in the editor and mappings kept separate from physical calibration."""

GOBOS = {"open": "Otwarty", "dots": "Punkty", "rings": "Pierścienie", "split": "Segmenty"}
SIM_GOBOS = {name: index for index, name in enumerate(GOBOS)}


def laser_presets(cal, key):
    return [{"id": name, "name": name} for name in dict.fromkeys(
        entry.get("name") for entry in cal["lasers"]["approved"] if entry.get("laser") == key
    ) if name]


def gobo_value(cal, name):
    mapping = cal["head"].get("gobos")
    value = mapping.get(name) if isinstance(mapping, dict) and isinstance(name, str) else None
    return value if type(value) is int and 0 <= value <= 255 else None


def laser_only(frame):
    return any(s.laser_only for s in frame.values())


def darken(frame, rig, *, keep_lasers=False):
    for key, state in frame.items():
        if keep_lasers and rig.fixtures[key].kind == "laser":
            continue
        state.intensity = state.strobe_hz = state.uv = 0.0
        state.music_strobe = state.own_strobe = False
