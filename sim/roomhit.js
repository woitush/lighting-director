// Where a beam from inside the room first meets a wall, the floor or the ceiling.
// Room coordinates: x along wall A (0..W), y into the room (0..D), z up (0..H).
export function roomHit(origin, dir, room) {
  const len = Math.hypot(dir[0], dir[1], dir[2]) || 1;
  const d = dir.map(c => c / len);
  const size = [room.W, room.D, room.H];
  let best = { dist: Infinity, normal: [0, 0, 1] };
  for (let axis = 0; axis < 3; axis++) {
    if (Math.abs(d[axis]) < 1e-9) continue;
    const wall = d[axis] > 0 ? size[axis] : 0;
    const t = (wall - origin[axis]) / d[axis];
    if (t >= 0 && t < best.dist) {
      const normal = [0, 0, 0]; normal[axis] = d[axis] > 0 ? -1 : 1;
      best = { dist: t, normal };
    }
  }
  best.point = origin.map((o, i) => o + d[i] * best.dist);
  return best;
}
