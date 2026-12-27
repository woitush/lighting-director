// The lamps as models, and how each hangs on its pipe:
//   head    small LED spot: square base clamped to the pipe, long flat arms, eight-sided head, short barrel
//   par     small flat PAR: eight-sided body with groups of cooling fins; par_uv: the larger round one with a fan
//   cob     deep black can with a riveted front ring and one big reflector
//   laser   "rgb": a box with an aluminium window ring; "green": low, wide, square window
// Every lamp hangs at the place the settings give it; the beam leaves from the front of its model.
// No particular make: common shapes of small club lamps. Nothing here knows about DMX: scene.js says where a lamp points.
export const PIPE = { off: 0.06, under: 0.2, r: 0.024 };       // metres from the wall, under the ceiling, radius (a scaffold tube)

const V3 = (...a) => new THREE.Vector3(...a);

// ---- shapes: parts of one material are baked into one mesh, so a lamp costs a handful of draws ----------------
function baked(parts) {
  const pos = [], nor = [], uv = [], v = V3(), nm = new THREE.Matrix3();
  for (const [part, m = new THREE.Matrix4()] of parts) {
    const g = part.index ? part.toNonIndexed() : part, p = g.attributes.position, n = g.attributes.normal, t = g.attributes.uv;
    nm.getNormalMatrix(m);
    for (let i = 0; i < p.count; i++) {
      v.fromBufferAttribute(p, i).applyMatrix4(m); pos.push(v.x, v.y, v.z);
      v.fromBufferAttribute(n, i).applyMatrix3(nm).normalize(); nor.push(v.x, v.y, v.z);
      uv.push(t ? t.getX(i) : 0, t ? t.getY(i) : 0);
    }
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  out.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3));
  out.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  return out;
}
const at = (x, y, z, rx = 0, ry = 0, rz = 0) => new THREE.Matrix4().compose(V3(x, y, z), new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz)), V3(1, 1, 1));

// A box with rounded upright edges and a small bevel all round (w along x, h along y, d along z).
function block(w, h, d, r = 0.006, b = 0.003) {
  const x = w / 2 - b, y = h / 2 - b, s = new THREE.Shape(); r = Math.min(r, x, y);
  s.moveTo(-x + r, -y); s.lineTo(x - r, -y); s.absarc(x - r, -y + r, r, -Math.PI / 2, 0); s.lineTo(x, y - r); s.absarc(x - r, y - r, r, 0, Math.PI / 2);
  s.lineTo(-x + r, y); s.absarc(-x + r, y - r, r, Math.PI / 2, Math.PI); s.lineTo(-x, -y + r); s.absarc(-x + r, -y + r, r, Math.PI, Math.PI * 1.5);
  const g = new THREE.ExtrudeGeometry(s, { depth: d - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelSegments: 1, curveSegments: 4 });
  g.translate(0, 0, -(d - 2 * b) / 2); return g;
}

// A body turned round z from [radius, z] points, back to front; every step of the outline keeps its sharp edge.
// sides: a round body (default) or, with flat, one with that many flat faces.
function turned(outline, sides = 32, flat = false) {
  const pos = [], nor = [], uv = [], e1 = V3(), e2 = V3(), a = V3(), b = V3(), c = V3(), n = V3(), turn = flat ? Math.PI / sides : 0;
  const point = (r, z, k) => { const t = k / sides * Math.PI * 2 + turn; return V3(Math.cos(t) * r, Math.sin(t) * r, z); };
  for (let i = 1; i < outline.length; i++) {
    const [r0, z0] = outline[i - 1], [r1, z1] = outline[i], len = Math.hypot(r1 - r0, z1 - z0) || 1, nr = (z1 - z0) / len, nz = -(r1 - r0) / len;
    const normal = (k) => { const t = k / sides * Math.PI * 2 + turn; return V3(Math.cos(t) * nr, Math.sin(t) * nr, nz); };
    for (let k = 0; k < sides; k++) {
      const p = [point(r0, z0, k), point(r0, z0, k + 1), point(r1, z1, k + 1), point(r1, z1, k)];
      const m = flat ? Array(4).fill(normal(k + 0.5)) : [normal(k), normal(k + 1), normal(k + 1), normal(k)];
      for (const tri of [[0, 1, 2], [0, 2, 3]]) {
        [a, b, c].forEach((v, q) => v.copy(p[tri[q]]));
        n.crossVectors(e1.subVectors(b, a), e2.subVectors(c, a));
        if (n.lengthSq() < 1e-16) continue;
        for (const q of n.dot(m[tri[0]]) < 0 ? [tri[0], tri[2], tri[1]] : tri) { pos.push(...p[q].toArray()); nor.push(...m[q].toArray()); uv.push(0, 0); }
      }
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  return g;
}
const rod = (r, len, sides = 12) => turned([[0, -len / 2], [r, -len / 2], [r, len / 2], [0, len / 2]], sides);
const round = (count, f) => Array.from({ length: count }, (_, i) => f(i / count * Math.PI * 2, i));

export function lampModels({ S, P, W, D, H, GLOW, std, canvasTexture }) {
  // A trace of self-light keeps the lamps findable in the dark.
  const black = std({ color: 0x17171a, roughness: 0.46, metalness: 0.1, emissive: 0x020203 });
  const dark = std({ color: 0x09090b, roughness: 0.8, emissive: 0x010101 });
  const zinc = std({ color: 0xc6c9cc, roughness: 0.4, metalness: 0.25, emissive: 0x030304 });
  const red = std({ color: 0x3a0708, roughness: 0.25, emissive: 0x180202 });
  const mesh = (geometry, material, parent) => { const m = new THREE.Mesh(geometry, material); parent.add(m); return m; };
  const group = (pos) => { const g = new THREE.Group(); g.position.copy(pos); S.add(g); return g; };
  const basis = (o, x, y, z) => o.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(x, y, z));

  // ---- lenses: what is seen looking into a lamp ---------------------------------------------------------------
  const lens = (draw) => canvasTexture([256, 256], (g) => { g.fillStyle = "#050505"; g.fillRect(0, 0, 256, 256); draw(g); });
  const diode = (g, x, y, r) => {
    const s = g.createRadialGradient(x, y, 0, x, y, r); s.addColorStop(0, "#fff"); s.addColorStop(0.42, "#d8d8d8"); s.addColorStop(0.72, "#5a5a5a"); s.addColorStop(0.9, "#8c8c8c"); s.addColorStop(1, "rgba(20,20,20,0)");
    g.fillStyle = s; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
  };
  const honeycomb = (step, r) => lens((g) => {          // rows of small lenses filling the round front
    for (let row = -9; row <= 9; row++) for (let i = -9; i <= 9; i++) {
      const x = (i + (row & 1) / 2) * step, y = row * step * 0.866;
      if (Math.hypot(x, y) < 122 - r) diode(g, 128 + x, 128 + y, r);
    }
  });
  const LENS = {
    par: honeycomb(29, 13.5), par_uv: lens((g) => { for (const [count, radius, r] of [[1, 0, 20], [6, 47, 20], [12, 96, 20]]) for (const a of round(count, t => t)) diode(g, 128 + Math.cos(a) * radius, 128 + Math.sin(a) * radius, r); }),
    // One chip in the middle of a big faceted mirror.
    cob: lens((g) => {
      for (let ring = 9; ring > 0; ring--) for (const a of round(32, t => t)) {
        const r = ring * 13.6, v = 235 - ring * 17 + ((ring + Math.round(a / Math.PI * 16)) & 1 ? 26 : -16);
        g.fillStyle = `rgb(${v},${v},${v})`; g.beginPath(); g.moveTo(128, 128); g.arc(128, 128, r, a, a + Math.PI / 16 + 0.01); g.fill();
      }
      const s = g.createRadialGradient(128, 128, 0, 128, 128, 34); s.addColorStop(0, "#fff"); s.addColorStop(0.7, "#fff"); s.addColorStop(1, "rgba(255,255,255,0)"); g.fillStyle = s; g.fillRect(90, 90, 76, 76);
    }),
    head: lens((g) => {
      const s = g.createRadialGradient(128, 128, 0, 128, 128, 124); s.addColorStop(0, "#fff"); s.addColorStop(0.5, "#eee"); s.addColorStop(0.8, "#8f8f8f"); s.addColorStop(0.93, "#cfcfcf"); s.addColorStop(1, "#111"); g.fillStyle = s; g.beginPath(); g.arc(128, 128, 124, 0, 7); g.fill();
    }),
  };
  const lensDisc = (kind, radius, parent, z) => {
    const m = mesh(new THREE.CircleGeometry(radius, 40), new THREE.MeshBasicMaterial({ map: LENS[kind] }), parent);
    m.position.z = z; m.layers.set(GLOW); return m.material;
  };

  // ---- on the pipe --------------------------------------------------------------------------------------------
  // Where a lamp is clamped: at its place, never inside a wall. inward: away from the nearest wall.
  const inside = (v, most) => Math.min(most - PIPE.off, Math.max(PIPE.off, v));
  function hang(pos) {
    const [x, y] = pos, z = Math.min(H - 0.05, pos[2]), side = Math.min(x, W - x) < Math.min(y, D - y);
    const inward = side ? V3(x < W / 2 ? 1 : -1, 0, 0) : V3(0, 0, y < D / 2 ? 1 : -1);
    const clamp = P(inside(x, W), inside(y, D), z);
    return { clamp, inward, along: V3(inward.z, 0, -inward.x) };
  }
  const roomAt = (v) => [v.x + W / 2, v.z + D / 2, v.y];
  // The ring round the pipe with the strap and the bolt that carry the lamp (towards: from the pipe to the lamp).
  function clampOn({ clamp, along }, towards, reach) {
    const g = group(clamp), y = V3().crossVectors(towards, along).normalize();
    basis(g, along.clone().normalize(), y, V3().crossVectors(along, y).normalize());        // z: to the lamp
    const ring = turned([[PIPE.r + 0.001, -0.016], [PIPE.r + 0.006, -0.016], [PIPE.r + 0.006, 0.016], [PIPE.r + 0.001, 0.016]], 24);
    mesh(baked([[ring, at(0, 0, 0, 0, Math.PI / 2)], [block(0.028, 0.006, reach - PIPE.r, 0.002, 0.001), at(0, 0.004, (reach + PIPE.r) / 2)],
      [rod(0.0055, 0.034, 8), at(0, 0, reach + 0.004)], [rod(0.011, 0.007, 6), at(0, 0, reach + 0.008)]]), zinc, g);
  }
  // Something carried on two arms turns about the line between them. `out` points from the pipe to the lamp.
  function carried(out) {
    let axis = null;
    return (d) => {
      const x = V3().crossVectors(out, d);
      if (x.lengthSq() < 1e-6) x.copy(axis || V3().crossVectors(out, Math.abs(out.y) < 0.9 ? V3(0, 1, 0) : V3(1, 0, 0)));
      x.normalize(); if (axis && axis.dot(x) < 0) x.negate();      // through the middle: keep the arms where they are
      return (axis = x);
    };
  }

  // ---- moving head ----------------------------------------------------------------------------------------------
  // mount: how this one really hangs (calibration), else 45 degrees out of the wall.
  const badge = std({ roughness: 0.35, map: canvasTexture([128, 128], (g) => {
    g.fillStyle = "#141416"; g.fillRect(0, 0, 128, 128); g.fillStyle = "#d8d8dc"; g.textAlign = "center";
    g.font = "bold 19px sans-serif"; g.fillText("LED", 64, 60); g.fillText("SPOT", 64, 83);
  }) });
  const headParts = {
    base: baked([[block(0.19, 0.19, 0.04, 0.012), at(0, 0, 0.02)], [turned([[0.124, 0.036], [0.1, 0.07], [0, 0.07]], 4, true)]]),
    vents: baked([-1, 1].flatMap(s => Array.from({ length: 11 }, (_, i) => [new THREE.BoxGeometry(0.006, 0.004, 0.018), at((i - 5) * 0.011, s * 0.095, 0.02)]))),
    yoke: baked([[rod(0.066, 0.014, 28), at(0, 0, -0.131)], [block(0.205, 0.074, 0.03, 0.01), at(0, 0, -0.112)],
      ...[-1, 1].flatMap(s => [[block(0.155, 0.078, 0.026, 0.028, 0.004), at(s * 0.095, 0, -0.047, 0, Math.PI / 2, 0)], [rod(0.026, 0.02, 20), at(s * 0.078, 0, 0, 0, Math.PI / 2)]])]),
    slots: baked([-1, 1].flatMap(s => [-1, 1].flatMap(t => Array.from({ length: 5 }, (_, i) => [new THREE.BoxGeometry(0.002, 0.016, 0.0035), at(s * 0.1085, t * 0.024, -0.112 + i * 0.008)])))),
    body: baked([[turned([[0, -0.1], [0.05, -0.1], [0.07, -0.078], [0.076, -0.03], [0.076, 0.025], [0.056, 0.07], [0, 0.07]], 8, true)],
      [turned([[0.05, 0.066], [0.05, 0.084], [0.047, 0.084], [0.047, 0.09], [0.051, 0.09], [0.051, 0.112], [0.047, 0.115], [0.041, 0.115], [0.04, 0.102]], 32)]]),
    grille: baked(Array.from({ length: 6 }, (_, i) => [[new THREE.BoxGeometry(0.07, 0.005, 0.004), at(0, (i - 2.5) * 0.011, -0.1005)]]).flat()),
  };
  function head(pos, mount) {
    const h = hang(pos), rad = Math.PI / 180;
    const down = (mount ? mount.axis_down_deg : 45) * rad;
    const out = mount ? V3(Math.cos(down) * Math.cos(mount.side_deg * rad), -Math.sin(down), Math.cos(down) * Math.sin(mount.side_deg * rad))
      : h.inward.clone().multiplyScalar(Math.cos(down)).add(V3(0, -Math.sin(down), 0));
    const start = PIPE.r + 0.05, pivot = h.clamp.clone().addScaledVector(out, start + 0.07 + 0.138);
    const base = group(h.clamp.clone().addScaledVector(out, start)), x = V3().crossVectors(V3(0, 1, 0), out);
    if (x.lengthSq() < 1e-6) x.copy(h.along);                    // straight down from the ceiling
    x.normalize();
    basis(base, x, V3().crossVectors(out, x), out);
    mesh(headParts.base, black, base); mesh(headParts.vents, dark, base);
    clampOn(h, out, start - 0.004);
    const yoke = group(pivot), body = group(pivot), axis = carried(out);
    mesh(headParts.yoke, black, yoke); mesh(headParts.slots, dark, yoke);
    for (const s of [-1, 1]) { const b = mesh(new THREE.CircleGeometry(0.03, 28), badge, yoke); b.position.set(s * 0.1086, 0, -0.012); b.rotation.set(0, s * Math.PI / 2, 0); }
    mesh(headParts.body, black, body); mesh(headParts.grille, dark, body);
    return { origin: roomAt(pivot), lens: lensDisc("head", 0.041, body, 0.106), front: 0.116,
      point(t, d) { const a = axis(d); basis(yoke, a, V3().crossVectors(out, a), out); basis(body, a, V3().crossVectors(d, a), d); } };
  }

  // ---- PARs and COBs ----------------------------------------------------------------------------------------------
  const back = (r, z) => [[block(r * 0.5, r * 0.18, 0.004, 0.003, 0.001), at(0, r * 0.62, z)]];
  const CAN = {
    par: { r: 0.1, reach: 0.17, drop: 0.055, wide: 0.112, lens: 0.084, z: 0.026, front: 0.034,
      black: baked([[turned([[0, -0.05], [0.066, -0.05], [0.086, -0.036], [0.092, -0.01], [0.092, 0.012], [0.1, 0.016], [0.1, 0.032], [0.088, 0.034], [0.084, 0.024]], 8, true)],
        ...round(6, a => [-1.5, -0.5, 0.5, 1.5].map(i => [block(0.03, 0.005, 0.05, 0.002, 0.001), at(Math.cos(a + i * 0.12) * 0.088, Math.sin(a + i * 0.12) * 0.088, -0.012, 0, 0, a)])).flat()]),
      dark: baked(round(7, (a, i) => [rod(0.0045, 0.002, 8), at(0.022 + (i ? Math.cos(a) * 0.018 : 0), -0.01 + (i ? Math.sin(a) * 0.018 : 0), -0.051)])) },
    par_uv: { r: 0.125, reach: 0.185, drop: 0.07, wide: 0.137, lens: 0.112, z: 0.036, front: 0.046,
      black: baked([[turned([[0, -0.07], [0.112, -0.07], [0.117, -0.066], [0.117, 0.018], [0.125, 0.022], [0.125, 0.043], [0.122, 0.046], [0.115, 0.046], [0.112, 0.034]], 40)]]),
      dark: baked([0.014, 0.024, 0.034].map(r => [turned([[r - 0.006, -0.0708], [r, -0.0708]], 24)])) },
    cob: { r: 0.12, reach: 0.21, drop: 0.105, wide: 0.13, lens: 0.09, z: 0.062, front: 0.076,
      black: baked([[turned([[0, -0.16], [0.048, -0.16], [0.052, -0.15], [0.078, -0.128], [0.1, -0.092], [0.106, -0.05], [0.109, -0.05], [0.112, 0.004], [0.115, 0.004], [0.118, 0.056], [0.122, 0.058], [0.122, 0.073], [0.119, 0.076], [0.094, 0.076], [0.09, 0.06]], 40)],
        ...round(4, a => [block(0.014, 0.052, 0.13, 0.004), at(Math.cos(a + 0.78) * 0.112, Math.sin(a + 0.78) * 0.112, 0.004, 0, 0, a + 0.78)])]),
      zinc: baked(round(16, a => [rod(0.0032, 0.003, 8), at(Math.cos(a) * 0.107, Math.sin(a) * 0.107, 0.0765)])),
      dark: baked([[block(0.05, 0.03, 0.006), at(0, 0, -0.161)]]) },
  };
  for (const c of Object.values(CAN)) {
    const len = Math.hypot(c.reach, c.drop) - PIPE.r - 0.03, w = c.wide;                       // the U of flat black steel
    c.arms = baked([...[-1, 1].flatMap(s => [[block(0.005, 0.03, len, 0.002, 0.001), at(s * w, 0, -len / 2 + 0.012)], [turned([[0, -0.012], [0.017, -0.012], [0.017, 0.012], [0, 0.012]], 8, true), at(s * (w + 0.014), 0, 0, 0, Math.PI / 2)],
      [rod(0.006, w - c.r + 0.03, 8), at(s * (c.r + w - 0.03) / 2, 0, 0, 0, Math.PI / 2)]]), [block(2 * w + 0.005, 0.03, 0.005, 0.002, 0.001), at(0, 0, -len + 0.013)]]);
    c.length = len;
  }
  const display = baked(back(0.1, 0));
  function can(pos, kind) {
    const c = CAN[kind], h = hang(pos), off = h.inward.clone().multiplyScalar(c.reach).add(V3(0, -c.drop, 0));
    const pivot = h.clamp.clone().add(off), out = off.clone().normalize();
    clampOn(h, out, off.length() - c.length + 0.012);
    const arms = group(pivot), body = group(pivot), axis = carried(out);
    mesh(c.arms, black, arms); mesh(c.black, black, body); mesh(c.dark, dark, body); if (c.zinc) mesh(c.zinc, zinc, body);
    const screen = mesh(display, red, body); screen.position.z = kind === "cob" ? -0.158 : kind === "par" ? -0.051 : -0.071; if (kind === "cob") screen.scale.setScalar(0.5);
    return { origin: roomAt(pivot), lens: lensDisc(kind, c.lens, body, c.z), rest: kind === "cob" ? 0.08 : 0.035, front: c.front,
      point(t, d) { const a = axis(d); basis(arms, a, V3().crossVectors(out, a), out); basis(body, a, V3().crossVectors(d, a), d); } };
  }

  // ---- laser ------------------------------------------------------------------------------------------------------
  const screws = (g, w, h) => { for (const [x, y] of [[14, 14], [w - 14, 14], [14, h - 14], [w - 14, h - 14]]) { g.fillStyle = "#8a8378"; g.beginPath(); g.arc(x, y, 6, 0, 7); g.fill(); g.fillStyle = "#1a1a1a"; g.fillRect(x - 4, y - 1, 8, 2); g.fillRect(x - 1, y - 4, 2, 8); } };
  const warning = (g, x, y, k, colour) => { g.fillStyle = colour; g.beginPath(); g.moveTo(x, y); g.lineTo(x + 26 * k, y + 44 * k); g.lineTo(x - 26 * k, y + 44 * k); g.fill(); g.fillRect(x - 26 * k, y + 50 * k, 52 * k, 16 * k); g.fillStyle = "#7c2a18"; g.beginPath(); g.arc(x, y + 29 * k, 6 * k, 0, 7); g.fill(); };
  const vents = (w, d, n) => [-1, 1].flatMap(s => n.map(i => [new THREE.BoxGeometry(0.004, 0.006, d - 0.01), at(s * (w / 2 + 0.001), i, -d / 2 - 0.006)]));
  const feet = (x, y) => [-1, 1].flatMap(s => [-0.04, -0.13].map(z => [turned([[0, -0.007], [0.009, -0.007], [0.011, 0.007], [0, 0.007]], 12), at(s * x, y, z, -Math.PI / 2)]));
  const LASER = {
    // RGB: a tall box, the window in an aluminium ring.
    rgb: { inward: 0.245, down: 0.055, exit: [-0.036, 0.03, 0.012], size: [0.188, 0.14], glass: new THREE.CircleGeometry(0.0265, 32),
      box: baked([[block(0.19, 0.142, 0.2, 0.02), at(0, 0, -0.106)], [block(0.202, 0.152, 0.008, 0.022, 0.002), at(0, 0, -0.004)], ...vents(0.19, 0.2, [-0.03, 0, 0.03]), ...feet(0.05, -0.077)]),
      ring: turned([[0.026, -0.002], [0.034, -0.002], [0.034, 0.012], [0.032, 0.014], [0.027, 0.014], [0.026, 0.002]], 40), face: canvasTexture([256, 192], (g) => {
        g.fillStyle = "#2b302e"; g.fillRect(0, 0, 256, 192); screws(g, 256, 192); warning(g, 192, 36, 1, "#b9b13c");
        g.fillStyle = "#e4e4e4"; g.textAlign = "center"; g.font = "bold 24px sans-serif"; g.fillText("RGB", 128, 148); g.font = "bold 17px sans-serif"; g.fillText("LASER", 128, 172); }) },
    // Green: low and wide, a square window right of the middle, hung on a black bracket under the pipe.
    green: { inward: 0.17, down: 0.085, exit: [0.014, 0.008, 0.004], size: [0.232, 0.094], glass: new THREE.PlaneGeometry(0.05, 0.047),
      box: baked([[block(0.23, 0.092, 0.15, 0.006), at(0, 0, -0.081)], [block(0.24, 0.102, 0.006, 0.009, 0.002), at(0, 0, -0.003)], ...vents(0.23, 0.15, [-0.02, 0.02]), ...feet(0.075, -0.052),
        ...[-1, 1].map(s => [block(0.004, 0.075, 0.05, 0.003, 0.001), at(s * 0.068, 0.07, -0.1)]), [block(0.14, 0.004, 0.05, 0.002, 0.001), at(0, 0.108, -0.1)]]),
      face: canvasTexture([320, 130], (g) => {
        g.fillStyle = "#1c1b1c"; g.fillRect(0, 0, 320, 130); for (let y = 0; y < 130; y += 2) { g.fillStyle = `rgba(255,255,255,${0.015 + ((y * 7) % 5) * 0.006})`; g.fillRect(0, y, 320, 1); }
        screws(g, 320, 130); warning(g, 118, 58, 0.42, "#e0b81c"); g.fillStyle = "#dcdcdc"; g.textAlign = "center"; g.font = "bold 23px sans-serif"; g.fillText("LASER", 262, 38); g.font = "bold 14px sans-serif"; g.fillText("GREEN", 262, 56);
        g.font = "9px sans-serif"; g.fillText("laser: never look into the beam", 180, 114); g.fillRect(72, 119, 200, 1); g.fillStyle = "#050505"; for (let i = 0; i < 8; i++) g.fillRect(12, 50 + i * 7, 9, 3); }) },
  };
  function laser(pos, name) {
    const c = LASER[name], h = hang(pos), front = h.clamp.clone().addScaledVector(h.inward, c.inward).add(V3(0, -c.down, 0)), g = group(front);
    const x = V3().crossVectors(V3(0, 1, 0), h.inward); basis(g, x, V3(0, 1, 0), h.inward);           // local z: into the room
    mesh(c.box, black, g); if (c.ring) mesh(c.ring, zinc, g).position.set(c.exit[0], c.exit[1], 0);
    mesh(new THREE.PlaneGeometry(...c.size), std({ map: c.face, roughness: 0.55, emissive: 0x020202 }), g).position.z = 0.0008;
    const eye = new THREE.MeshBasicMaterial({ color: 0x020202 }), glass = mesh(c.glass, eye, g); glass.position.set(c.exit[0], c.exit[1], 0.003); glass.layers.set(GLOW);
    clampOn(h, c.ring ? h.inward : V3(0, -1, 0), 0.04);
    g.updateMatrixWorld();
    return { eye, exit: V3(...c.exit).applyMatrix4(g.matrixWorld) };
  }
  return { head, can, laser };
}
