"""Last guard before the lamps, on the addresses of the settings file (independent of the show and the channel maps)."""


def risky(rig) -> dict[str, range]:
    """The addresses of every laser and of the smoke machine: key -> all its channels."""
    return {key: f.addresses for key, f in rig.fixtures.items() if f.kind in ("laser", "fog")}


def guard(dmx: bytes, cal: dict, rig) -> bytes:
    """Zero fog unless it is allowed, and every laser without an allowed, approved look."""
    out = bytearray(dmx)
    approved = {entry.get("laser") for entry in cal["lasers"]["approved"]} if rig.allow["lasers"] else set()
    fog = rig.allow["fog"] and cal.get("fog", {}).get("verified")
    for key, addresses in risky(rig).items():
        if key not in approved and not (rig.fixtures[key].kind == "fog" and fog):
            out[addresses.start - 1:addresses.stop - 1] = bytes(len(addresses))
    return bytes(out)
