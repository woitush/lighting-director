"""How the moving heads really hang, worked out from spots they were aimed at by hand.

Each hand-aimed spot says: this head, at this pan and tilt, lights this point of the room. `fit` finds the
mounting that explains them all: how steeply each head looks down, which way it is turned and where its pan
starts, plus the two ranges they share. What is left over is kept as anchors: at the aimed spots the heads
go exactly where they were put (rig._pull), and the correction fades with the distance from them.
"""

from __future__ import annotations

import math

import numpy as np

START = {"pan_range": 540.0, "tilt_range": 180.0, "pan_zero": 180.0, "axis_down": 50.0, "turn": 10.0}


def _beams(settings, pan_range, tilt_range, zero, down, side):
    s, a = math.radians(down), math.radians(side)
    n = np.array([math.cos(s) * math.cos(a), math.cos(s) * math.sin(a), -math.sin(s)])
    u = np.array([-math.sin(a), math.cos(a), 0.0])
    w = np.cross(n, u)
    away = np.radians((settings[:, 1] / 65535 - 0.5) * tilt_range)
    around = np.radians(zero - (settings[:, 0] / 65535 - 0.5) * pan_range)
    return (np.cos(away)[:, None] * n
            + np.sin(away)[:, None] * (np.cos(around)[:, None] * u + np.sin(around)[:, None] * w))


def _least_squares(x, f, rounds=60):
    damp, r = 1.0, f(x)
    cost = r @ r
    for _ in range(rounds):
        jac = np.stack([(f(x + step) - r) / 1e-3 for step in np.eye(len(x)) * 1e-3], 1)
        normal = jac.T @ jac
        while damp < 1e9:
            y = x + np.linalg.solve(normal + damp * np.diag(np.diag(normal) + 1e-9), -jac.T @ r)
            new = f(y)
            if new @ new < cost:
                break
            damp *= 4
        else:
            break
        gain, x, r, cost, damp = cost - new @ new, y, new, new @ new, damp / 5
        if gain < 1e-6:
            break
    return x


def fit(points: list[dict], places: dict[str, tuple[float, float, float]]) -> dict:
    """points: [{"head", "pan", "tilt", "target": [x, y, z]}]; places: head -> where it hangs (metres).

    Returns {"pan_range_deg", "tilt_range_deg", "mounts": {head: {...}}, "miss_deg": {head: [one per point]}}.
    Heads without points get the shared values. The start values keep the answer sensible with few points."""
    heads = sorted(places)
    middle = [sum(p[i] for p in places.values()) / len(places) for i in (0, 1)]
    facing = {h: 0.0 if places[h][0] < middle[0] else 180.0 for h in heads}
    inward = {h: (1.0 if places[h][1] < middle[1] else -1.0) * (1.0 if facing[h] == 0.0 else -1.0) for h in heads}
    rows = {h: [p for p in points if p["head"] == h] for h in heads}
    knobs = {h: np.array([[p["pan"], p["tilt"]] for p in rows[h]], float).reshape(-1, 2) for h in heads}
    want = {}
    for h in heads:
        way = np.array([p["target"] for p in rows[h]], float).reshape(-1, 3) - np.array(places[h], float)
        want[h] = way / np.linalg.norm(way, axis=1)[:, None]
    count = len(heads)

    def parts(x):
        return x[0], x[1], x[2:2 + count], x[2 + count:2 + 2 * count], x[2 + 2 * count:]

    def misses(x):
        pan_range, tilt_range, zero, down, turn = parts(x)
        return [np.degrees(_beams(knobs[h], pan_range, tilt_range, zero[i], down[i], facing[h] + turn[i]) - want[h])
                for i, h in enumerate(heads)]

    def residual(x):
        pan_range, tilt_range, zero, down, turn = parts(x)
        keep = np.concatenate([[(pan_range - START["pan_range"]) / 40, (tilt_range - START["tilt_range"]) / 8],
                               (zero - zero.mean()) / 3, (down - down.mean()) / 3, [(down.mean() - START["axis_down"]) / 10],
                               turn / 20])
        return np.concatenate([m.ravel() for m in misses(x)] + [keep])

    x0 = np.array([START["pan_range"], START["tilt_range"]] + [START["pan_zero"]] * count
                  + [START["axis_down"]] * count + [START["turn"] * inward[h] for h in heads])
    x = _least_squares(x0, residual) if points else x0
    pan_range, tilt_range, zero, down, turn = parts(x)
    mounts, miss = {}, {}
    for i, h in enumerate(heads):
        got = _beams(knobs[h], pan_range, tilt_range, zero[i], down[i], facing[h] + turn[i])
        mounts[h] = {"axis_down_deg": round(float(down[i]), 3), "side_deg": round(float(facing[h] + turn[i]), 3),
                     "pan_zero_deg": round(float(zero[i]), 3),
                     "anchors": [{"want": np.round(a, 5).tolist(), "got": np.round(b, 5).tolist()}
                                 for a, b in zip(want[h], got)]}
        miss[h] = [round(math.degrees(math.acos(max(-1.0, min(1.0, float(a @ b))))), 1) for a, b in zip(want[h], got)]
    return {"pan_range_deg": round(float(pan_range), 3), "tilt_range_deg": round(float(tilt_range), 3),
            "mounts": mounts, "miss_deg": miss}
