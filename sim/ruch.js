// The preview moves like the real things: a head needs time to turn, and without smoke a beam is barely seen.

export const HEAD_PAN_DEG_S = 200, HEAD_TILT_DEG_S = 170;      // by eye for a small LED spot; not measured on ours
export const AIR = 0.4;                                        // the haze the simulator alone draws, as after a little smoke

// One step from where a head is to where it was sent, [pan, tilt] in 16-bit values.
export function turn(now, want, seconds, head) {
  const most = [HEAD_PAN_DEG_S / head.pan_range_deg, HEAD_TILT_DEG_S / head.tilt_range_deg].map(share => share * 65535 * seconds);
  return now.map((v, i) => v + Math.max(-most[i], Math.min(most[i], want[i] - v)));
}

// How bright beams are in this much haze: clear air leaves a trace of them, then they grow up to AIR and past it.
export const beamIn = (haze, base) => (base + Math.max(haze, AIR)) * (haze >= AIR ? 1 : 0.05 + 0.95 * haze / AIR);
