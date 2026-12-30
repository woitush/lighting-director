import { decode } from "./decode.js";
import { roomHit } from "./roomhit.js";
import { drawVisual, visualTimeline } from "./visuals.js";

export const MODES = { "3d": "3D pokoju", plan: "Plan 2D", tv: "Wizuale na TV", off: "Wyłączony" };
let dependencies;
function script(src) {
  return new Promise((resolve, reject) => {
    const tag = document.createElement("script");
    tag.src = src;
    tag.onload = resolve;
    tag.onerror = () => { tag.remove(); reject(new Error("Nie udało się wczytać podglądu 3D.")); };
    document.head.append(tag);
  });
}
function three() {
  if (!dependencies) dependencies = (async () => {
    if (!window.THREE) await script("https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js");
    if (!window.THREE.OrbitControls) await script("https://cdn.jsdelivr.net/npm/three@0.128.0/examples/js/controls/OrbitControls.js");
    return import("./scene.js");
  })().catch(error => { dependencies = null; throw error; });
  return dependencies;
}

export function frameStream(receive, lost = () => {}) {
  let source, mode;
  return {
    set(next) {
      if (mode === next) return;
      source?.close();
      mode = next;
      if (!next) return;
      const current = source = new EventSource(next === "status" ? "/live/stream?status=1" : "/live/stream");
      current.onmessage = ({ data }) => { if (source === current && mode) receive(JSON.parse(data)); };
      current.onerror = () => { if (source === current && mode) lost(); };
    },
  };
}

function cssColor(rgb, opacity) {
  return `rgba(${rgb.map(n => Math.round(n * 255)).join(",")},${opacity})`;
}

function plan(ctx, width, height, rig, dmx, home) {
  const { room, crowd_zone: zone, dj_console: dj } = rig.room;
  const W = room.width_m, D = room.depth_m, H = room.ceiling_m;
  const size = Math.min(width * .86 / W, height * .78 / D);
  const left = (width - W * size) / 2, top = (height - D * size) / 2;
  const x = n => left + n * size, y = n => top + n * size;
  ctx.fillStyle = "#0e1117";
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = "#171b24";
  ctx.strokeStyle = "#515866";
  ctx.lineWidth = 2;
  ctx.fillRect(left, top, W * size, D * size);
  ctx.strokeRect(left, top, W * size, D * size);
  ctx.fillStyle = "#232838";
  if (zone) ctx.fillRect(x(zone.x1), y(zone.y1), (zone.x2 - zone.x1) * size, (zone.y2 - zone.y1) * size);
  if (dj) ctx.fillRect(x(dj.x) - size * .5, y(dj.y) - size * .27, size, size * .54);
  const decoded = decode(dmx, rig);
  const radius = Math.max(3, size * .043);
  for (const fixture of rig.fixtures) {
    if (!fixture.pos) continue;
    const light = decoded[fixture.key];
    if (fixture.kind === "laser" || fixture.kind === "fog" || !light) continue;
    const [fx, fy] = fixture.pos;
    const active = light.intensity > .01 || light.uv > .01;
    const rgb = light.uv > light.intensity ? [.49, .19, 1] : light.color;
    if (active && light.dir) {
      const hit = roomHit(fixture.pos, light.dir, { W, D, H });
      if (Number.isFinite(hit.dist)) {
        ctx.strokeStyle = cssColor(rgb, .3 + light.intensity * .6);
        ctx.lineWidth = radius * .55;
        ctx.beginPath();
        ctx.moveTo(x(fx), y(fy));
        ctx.lineTo(x(hit.point[0]), y(hit.point[1]));
        ctx.stroke();
      }
    }
    ctx.fillStyle = active ? cssColor(rgb, .6 + .4 * light.intensity) : "#454959";
    ctx.beginPath();
    ctx.arc(x(fx), y(fy), radius, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#9ca4b3";
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  for (const fixture of rig.home || []) {
    const color = home?.[fixture.key] || home?.[fixture.id];
    ctx.strokeStyle = ctx.fillStyle = Array.isArray(color) ? cssColor(color.map(n => n / 255), .9) : "#454959";
    if (fixture.path?.length) {
      ctx.lineWidth = Math.max(2, radius * .6);
      ctx.beginPath();
      fixture.path.forEach(([px, py], i) => { if (i) ctx.lineTo(x(px), y(py)); else ctx.moveTo(x(px), y(py)); });
      ctx.stroke();
    } else if (fixture.pos) ctx.fillRect(x(fixture.pos[0]) - radius * .55, y(fixture.pos[1]) - radius * .55, radius * 1.1, radius * 1.1);
  }
}

export function preview({ view, rig, mode, dj = true, onFps = () => {}, onError = () => {} }) {
  let scene, canvas, ctx, running = false, disposed = false, observer, request = 0;
  let initializing = false, haze = null, laserDark = false;
  let drawAt = 0, fpsAt = 0, count = 0, next, dmx = new Uint8Array(512), home, lastBlack = false;
  const visuals = visualTimeline();
  const render = ts => {
    if (!running || disposed) return;
    request = requestAnimationFrame(render);
    const interval = (dj || mode !== "3d") ? 1000 / 30 : 0;
    const elapsed = ts - drawAt;
    if (elapsed < interval - 1) return;
    drawAt = interval && elapsed < 2 * interval ? drawAt + interval : ts;
    if (next && mode !== "tv") {
      if (next.dmx) {
        const bin = atob(next.dmx);
        for (let i = 0; i < dmx.length; i++) dmx[i] = bin.charCodeAt(i);
        home = next.home;
        scene?.apply(dmx);
        scene?.home(home);
      }
      haze = next.haze ?? null;
      laserDark = next.visual?.laser_only === true;
      scene?.setHaze(haze);
      scene?.setLaserDark?.(laserDark);
      next = null;
    }
    if (scene) { if (scene.render() === false) return; }
    else if (ctx && mode === "plan") plan(ctx, canvas.width, canvas.height, rig, dmx, home);
    else if (ctx) {
      const frame = visuals.frame(ts);
      if (frame.black && lastBlack) return;
      lastBlack = frame.black;
      drawVisual(ctx, canvas.width, canvas.height, frame);
    } else return;
    count++;
    if (!fpsAt) fpsAt = ts;
    if (ts - fpsAt >= 750) {
      onFps(lastBlack ? 0 : Math.round((count - 1) * 1000 / (ts - fpsAt)));
      count = 1;
      fpsAt = ts;
    } else if (lastBlack) onFps(0);
  };
  function resize() {
    if (!running) return;
    scene?.resize();
    if (!canvas) return;
    const w = Math.max(1, view.clientWidth), h = Math.max(1, view.clientHeight);
    const scale = Math.min(1, 1280 / w, 720 / h);
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    lastBlack = false;
  }
  async function initialize() {
    try {
      if (mode === "3d") {
        const { createScene } = await three();
        if (disposed || !running) return;
        scene = createScene(rig, view);
        scene.setQuality?.(dj ? 2 : 0, { fixed: dj });
        scene.apply(dmx, true);
        scene.home(home);
        scene.setHaze(haze);
        scene.setLaserDark?.(laserDark);
      } else {
        canvas = document.createElement("canvas");
        canvas.style.cssText = "width:100%;height:100%;display:block";
        canvas.setAttribute("aria-label", MODES[mode]);
        ctx = canvas.getContext("2d", { alpha: false });
        if (!ctx) throw new Error("Brak renderera 2D");
        view.append(canvas);
      }
      observer = new ResizeObserver(resize);
      observer.observe(view);
      resize();
    } catch (error) {
      if (!disposed) onError(error);
    } finally {
      initializing = false;
    }
  }
  return {
    push(event) {
      if (mode === "tv") visuals.push(event, performance.now());
      else if (event.dmx) next = event;
    },
    still(bytes, values) {
      next = null;
      dmx = bytes;
      home = values;
      laserDark = false;
      scene?.apply(dmx, true);
      scene?.home(home);
      scene?.setLaserDark?.(false);
    },
    active(on) {
      if (disposed || running === on) return;
      running = on;
      if (on) {
        if (!scene && !canvas && !initializing) {
          initializing = true;
          initialize();
          if (disposed) return;
        }
        resize();
        request = requestAnimationFrame(render);
      } else {
        cancelAnimationFrame(request);
        onFps(0);
        count = fpsAt = drawAt = 0;
      }
    },
    stop() {
      this.active(false);
      disposed = true;
      observer?.disconnect();
      if (scene?.dispose) scene.dispose();
      else { scene?.renderer.dispose(); scene?.renderer.forceContextLoss(); }
      view.replaceChildren();
    },
  };
}
