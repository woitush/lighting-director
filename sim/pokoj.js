// What stands in the room: the furniture and the pipes of the settings file ("furniture", "pipes"), drawn from simple
// shapes. Room coordinates as everywhere: x along wall A from wall D, y from wall A into the room, z up.
// A piece: { kind, x, y, turn }: the middle of its place on the floor and the way it faces, in degrees
// (0 = away from wall A, 90 = away from wall D, 180 = away from wall C, 270 = away from wall B).
// Only things that do not depend on the show are here; lamps are made by scene.js.
import { PIPE } from "./lampy.js";

// kind -> [width, depth] on the floor, [height, how high it starts] on the wall behind it, for the soft shade
const SIZE = { desk: [1.7, 0.75, 0.95], table: [1.1, 0.7, 0.74], sofa: [2.1, 0.9, 0.85], speaker: [0.42, 0.42, 1.7], cabinet: [0.8, 0.42, 1.8],
  door: [0.95, 0.06, 2.1], window: [1.2, 0.08, 2.2], plant: [0.4, 0.4, 1.2] };

export function furnish({ S, P, W, D, GLOW, std, canvasTexture, mesh, grain, room }) {
  const rgb = (c, roughness = 0.85) => std({ color: c, roughness });
  const white = std({ color: 0xc9c9cc, roughness: 0.55 }), black = std({ color: 0x101013, roughness: 0.55 }), zinc = std({ color: 0xc6c9cc, roughness: 0.4, metalness: 0.25, emissive: 0x030304 });
  const steel = std({ color: 0x8d9095, roughness: 0.35, metalness: 0.75 }), wood = rgb(0x8a6a48, 0.6);
  const lit = (map, k) => new THREE.MeshBasicMaterial({ map, color: new THREE.Color(k, k, k) });
  const box = (parent, w, h, d, at, material) => mesh(new THREE.BoxGeometry(w, h, d), material, parent, at);
  const disc = (parent, r, at, material) => mesh(new THREE.CircleGeometry(r, 32), material, parent, at);

  // The pipes the lamps hang on, with a holder to the wall or ceiling near each end and in the middle.
  const high = room.room.ceiling_m - PIPE.under;
  for (const [a, b] of room.pipes || []) {
    const p = P(...a, high), q = P(...b, high), len = p.distanceTo(q); if (len < 0.1) continue;
    const g = new THREE.CylinderGeometry(PIPE.r, PIPE.r, len, 20); g.rotateX(Math.PI / 2);
    mesh(g, zinc, S, p.clone().add(q).multiplyScalar(0.5).toArray()).lookAt(q);
    for (const t of [0.12, 0.5, 0.88]) {
      const hold = new THREE.Group(); hold.position.copy(p).lerp(q, t); S.add(hold); hold.lookAt(q);
      const ring = new THREE.CylinderGeometry(PIPE.r + 0.005, PIPE.r + 0.005, 0.045, 20); ring.rotateX(Math.PI / 2); mesh(ring, steel, hold);
      box(hold, 0.02, PIPE.under, 0.03, [0, PIPE.under / 2, 0], steel);
    }
  }

  // ---- the pieces, each built standing on the floor with its front towards +z
  const weave = grain.clone(); weave.needsUpdate = true; weave.repeat.set(3, 3);
  const cloth = std({ color: 0x56606b, roughness: 0.96, bumpMap: weave, bumpScale: 0.0022 });
  const waves = canvasTexture([256, 144], (g, w, h) => {              // a made-up player: two sound pictures and a list
    g.fillStyle = "#04060c"; g.fillRect(0, 0, w, h);
    for (const [y, col] of [[30, "#2a8cff"], [66, "#ff7a2a"]]) for (let x = 6; x < w - 6; x += 3) {
      const a = (0.25 + 0.75 * Math.abs(Math.sin(x * 0.13) * Math.sin(x * 0.037 + y))) * 15; g.fillStyle = col; g.fillRect(x, y - a, 2, a * 2);
    }
    g.fillStyle = "#151924"; for (let i = 0; i < 7; i++) g.fillRect(8, 94 + i * 6, w - 16, 3);
  });
  const deckMap = canvasTexture([512, 256], (g, w, h) => {            // two turntables, a mixer and rows of pads
    g.fillStyle = "#0b0b0d"; g.fillRect(0, 0, w, h);
    for (const cx of [100, 412]) {
      g.fillStyle = "#1d1d22"; g.beginPath(); g.arc(cx, 96, 70, 0, 7); g.fill();
      g.strokeStyle = "#2ad0ff"; g.lineWidth = 3; g.beginPath(); g.arc(cx, 96, 60, -1.9, 0.9); g.stroke();
      const pads = ["#ff3a30", "#ff9a1f", "#35e06a", "#2ad0ff"];
      for (let i = 0; i < 8; i++) { g.fillStyle = pads[i % 4]; g.globalAlpha = i < 4 ? 0.95 : 0.35; g.fillRect(cx - 78 + (i % 4) * 40, 186 + (i >> 2) * 32, 30, 22); }
      g.globalAlpha = 1;
    }
    g.fillStyle = "#17171b"; g.fillRect(196, 10, 120, 236);
    for (let i = 0; i < 4; i++) { g.fillStyle = "#050506"; g.fillRect(212 + i * 26, 120, 6, 100); g.fillStyle = "#c9c9d0"; g.fillRect(207 + i * 26, 150 + (i * 23) % 50, 16, 9); }
  });
  const BUILD = {
    desk(g) {
      box(g, 1.7, 0.05, 0.75, [0, 0.925, 0], black); box(g, 1.66, 0.88, 0.03, [0, 0.46, 0.34], rgb(0x17171b, 0.95));     // the cloth in front
      for (const x of [-0.8, 0.8]) for (const z of [-0.33, 0.3]) box(g, 0.05, 0.9, 0.05, [x, 0.45, z], steel);
      const deck = mesh(new THREE.BoxGeometry(0.64, 0.06, 0.34), [black, black, std({ map: deckMap, emissiveMap: deckMap, emissive: 0xffffff, emissiveIntensity: 0.55, roughness: 0.5 }), black, black, black], g, [-0.15, 0.98, -0.1]);
      deck.rotation.y = Math.PI;                                       // the one who plays stands behind the desk
      const lap = new THREE.Group(); lap.position.set(0.5, 0.955, -0.02); lap.rotation.y = Math.PI - 0.3; g.add(lap);
      box(lap, 0.34, 0.016, 0.24, [0, 0, 0], steel); const lid = new THREE.Group(); lid.position.set(0, 0, -0.12); lid.rotation.x = -0.28; lap.add(lid);
      box(lid, 0.34, 0.22, 0.01, [0, 0.11, 0], steel); mesh(new THREE.PlaneGeometry(0.32, 0.19), lit(waves, 0.9), lid, [0, 0.11, 0.006]).layers.set(GLOW);
      const glow = new THREE.PointLight(0x4a78ff, 0.05, 1.6, 2); glow.position.set(0.5, 1.15, -0.4); g.add(glow);
    },
    table(g) { box(g, 1.1, 0.04, 0.7, [0, 0.72, 0], wood); for (const x of [-0.5, 0.5]) for (const z of [-0.3, 0.3]) box(g, 0.05, 0.7, 0.05, [x, 0.35, z], wood); },
    cabinet(g) { box(g, 0.8, 1.8, 0.42, [0, 0.9, 0], white); box(g, 0.006, 1.7, 0.004, [0, 0.9, 0.212], black); for (const x of [-0.05, 0.05]) box(g, 0.015, 0.16, 0.02, [x, 0.95, 0.22], steel); },
    speaker(g) {
      for (let i = 0; i < 3; i++) { const leg = box(g, 0.03, 0.62, 0.03, [Math.sin(i * 2.094) * 0.14, 0.3, Math.cos(i * 2.094) * 0.14], black); leg.rotation.set(-Math.cos(i * 2.094) * 0.42, 0, Math.sin(i * 2.094) * 0.42); }
      box(g, 0.035, 0.6, 0.035, [0, 0.75, 0], black); box(g, 0.36, 0.66, 0.34, [0, 1.36, 0], rgb(0x141417, 0.7));
      for (const [y, r] of [[1.23, 0.135], [1.55, 0.055]]) { disc(g, r + 0.012, [0, y, 0.1712], steel); disc(g, r, [0, y, 0.1722], rgb(0x08080a, 0.9)); disc(g, r * 0.35, [0, y, 0.1732], rgb(0x1c1c20, 0.5)); }
    },
    sofa(g) {
      // A box with round edges (r); puff: how much its middle swells, as a stuffed cushion does.
      const soft = (w, h, d, r, puff, at, tilt = 0) => {
        const b = new THREE.BoxGeometry(w, h, d, 14, 10, 10), q = b.attributes.position, half = [w / 2, h / 2, d / 2], v = new THREE.Vector3(), core = new THREE.Vector3();
        for (let i = 0; i < q.count; i++) {
          v.fromBufferAttribute(q, i); core.set(...["x", "y", "z"].map((k, j) => Math.max(r - half[j], Math.min(half[j] - r, v[k]))));
          v.sub(core); if (v.lengthSq() > 0) v.setLength(r); v.add(core);
          const [a, c, e] = ["x", "y", "z"].map((k, j) => 1 - (v[k] / half[j]) ** 2), fat = 1 + puff * Math.max(0, a) * Math.max(0, h < d ? e : c);
          if (h < d) v.y *= fat; else v.z *= fat;
          q.setXYZ(i, v.x, v.y, v.z);
        }
        b.computeVertexNormals(); const m = mesh(b, cloth, g, at); m.rotation.x = tilt;
      };
      soft(2.1, 0.36, 0.86, 0.04, 0, [0, 0.22, 0]); soft(2.1, 0.62, 0.2, 0.07, 0, [0, 0.52, -0.33]);
      for (const x of [-0.45, 0.45]) { soft(0.88, 0.16, 0.66, 0.055, 0.25, [x, 0.46, 0.08]); soft(0.86, 0.42, 0.18, 0.07, 0.3, [x, 0.7, -0.2], -0.18); }
      for (const x of [-1.0, 1.0]) soft(0.18, 0.58, 0.88, 0.06, 0, [x, 0.33, 0]);
    },
    door(g) { box(g, 0.95, 2.1, 0.03, [0, 1.05, 0.015], white); box(g, 0.83, 2.02, 0.03, [0, 1.02, 0.03], rgb(0xd6d2d2, 0.4)); box(g, 0.11, 0.02, 0.03, [0.33, 1.05, 0.075], steel); },
    window(g) {
      mesh(new THREE.PlaneGeometry(1.12, 1.22), std({ color: 0x0b1220, roughness: 0.08, metalness: 0.1, emissive: 0x000102 }), g, [0, 1.55, 0.02]);
      for (const s of [-1, 1]) { box(g, 0.06, 1.3, 0.05, [s * 0.57, 1.55, 0.025], white); box(g, 1.2, 0.06, 0.05, [0, 1.55 + s * 0.62, 0.025], white); }
      box(g, 0.05, 1.2, 0.04, [0, 1.55, 0.025], white);
    },
    plant(g) {
      mesh(new THREE.CylinderGeometry(0.17, 0.13, 0.32, 24), rgb(0x9c9488, 0.8), g, [0, 0.16, 0]);
      const leaf = std({ color: 0x2f5d34, roughness: 0.7, side: THREE.DoubleSide });
      for (let i = 0; i < 16; i++) { const a = i * 2.4, m = mesh(new THREE.PlaneGeometry(0.09, 0.62, 1, 4), leaf, g, [Math.cos(a) * 0.12, 0.62 + (i % 4) * 0.07, Math.sin(a) * 0.12]); m.rotation.set(0.35 + (i % 3) * 0.16, Math.PI / 2 - a, 0, "YXZ"); }
    },
  };

  // Where things touch the floor and the walls, for the soft shade there (scene.js, shade()); u to the right as seen from the room.
  const touching = { floor: [], A: [], B: [], C: [], D: [] };
  for (const piece of room.furniture || []) {
    const size = SIZE[piece.kind]; if (!size) continue;
    const turn = (piece.turn || 0) * Math.PI / 180, [w, d, h] = size, g = new THREE.Group();
    g.position.copy(P(piece.x, piece.y, 0)); g.rotation.y = turn; S.add(g); BUILD[piece.kind](g);
    const side = Math.abs(Math.sin(turn)) > 0.7, across = side ? d : w, deep = side ? w : d, flat = piece.kind === "door" || piece.kind === "window";
    if (!flat) touching.floor.push([piece.x, piece.y, across, deep, 0.14, 0.55]);
    const low = piece.kind === "window" ? 0.9 : 0, mark = (u, wide) => [u, (h + low) / 2, wide, h - low, 0.12, 0.45], near = 0.35;
    if (piece.y - deep / 2 < near) touching.A.push(mark(piece.x, across));
    if (piece.y + deep / 2 > D - near) touching.C.push(mark(W - piece.x, across));
    if (piece.x - across / 2 < near) touching.D.push(mark(D - piece.y, deep));
    if (piece.x + across / 2 > W - near) touching.B.push(mark(piece.y, deep));
  }
  return touching;
}
