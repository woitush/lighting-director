// A frozen editor frame. This inspector never sends a transport or output command.
document.addEventListener("DOMContentLoaded", () => {
  const stage = document.querySelector("#stagemsg")?.parentElement;
  const views = stage?.querySelector(".ov-views");
  if (!stage || !views) return;

  const launch = document.createElement("button");
  launch.textContent = "Sprawdź lampę";
  launch.title = "Otwórz inspektor lub użyj Shift + klik na lampie w 3D.";
  launch.type = "button";
  views.append(launch);

  const dialog = document.createElement("dialog");
  dialog.className = "ld-inspector";
  dialog.setAttribute("aria-labelledby", "ld-inspector-title");
  dialog.innerHTML = `
    <form method="dialog" class="ld-inspector-head">
      <h2 id="ld-inspector-title">Co steruje lampą</h2>
      <button class="btn" aria-label="Zamknij inspektor">Zamknij</button>
    </form>
    <div class="ld-inspector-tools">
      <label>Lampa <select aria-label="Lampa"></select></label>
      <label>Pokaż <select aria-label="Pokaż"><option value="">Pełny pokaz</option>
        <option value="import">Bez importu SoundSwitch</option>
        <option value="auto">Bez automatu</option></select></label>
      <button class="btn" type="button" data-refresh>Odśwież</button>
    </div>
    <p role="status" data-status></p>
    <div class="ld-inspector-scene" data-scene></div>
    <ol data-trace></ol>
  `;
  const style = document.createElement("style");
  style.textContent = `
    .ld-inspector { width: min(680px, 94vw); max-height: 84vh; padding: 1.1rem; border: 1px solid var(--line2,#4a4b50);
      border-radius: .65rem; color: var(--text,#eee); background: var(--panel,#1a1c1f); }
    .ld-inspector::backdrop { background: #08090bdc; }
    .ld-inspector-head,.ld-inspector-tools { display: flex; flex-wrap: wrap; align-items: center; gap: .75rem; }
    .ld-inspector-head { justify-content: space-between; margin-bottom: .85rem; }
    .ld-inspector-head h2 { margin: 0; font-size: 1.2rem; }
    .ld-inspector label { display: grid; gap: .25rem; }
    .ld-inspector select { color: inherit; background: var(--panel2,#23272e); padding: .3rem; }
    .ld-inspector-scene { display: flex; gap: .35rem; flex-wrap: wrap; margin: .65rem 0; }
    .ld-inspector-scene button { color: inherit; background: var(--panel2,#23272e); border: 1px solid var(--line2,#3b414c);
      border-radius: .35rem; padding: .35rem; cursor: pointer; }
    .ld-inspector-scene button[aria-pressed=true] { border-color: var(--accent,#a78bfa); }
    .ld-inspector-scene i { display: block; height: .45rem; border-radius: .2rem; margin-bottom: .24rem; }
    .ld-inspector li { margin: .45rem 0; }
  `;
  document.head.append(style);
  document.body.append(dialog);
  const [fixture, layer] = dialog.querySelectorAll("select");
  const status = dialog.querySelector("[data-status]");
  const scene = dialog.querySelector("[data-scene]");
  const trace = dialog.querySelector("[data-trace]");
  const percent = value => `${Math.round(value * 100)}%`;
  const rgb = color => `rgb(${color.map(v => Math.round(v * 255)).join(", ")})`;
  const typeNames = { par: "PAR", par_uv: "PAR UV", head: "Głowa", cob: "COB", laser: "Laser", fog: "Dym" };
  const fields = { intensity: "jasność", color: "kolor", target: "pozycja", strobe_hz: "strobo", uv: "UV", look: "look" };
  const effects = { fragment: "import SoundSwitch", blackout: "blackout", autoloop: "autoloop", fade: "jasność" };
  let context;
  let selectedKey = "";
  let requestNo = 0;
  const value = (name, v) => {
    if (v == null) return "—";
    if (name === "color") return rgb(v);
    if (name === "target") return v.map(x => x.toFixed(2)).join(", ");
    if (name === "intensity" || name === "uv") return percent(v);
    return String(v);
  };
  const name = f => `${typeNames[f.kind] ?? f.kind} ${f.address}`;

  async function load() {
    const request = ++requestNo;
    scene.replaceChildren();
    trace.replaceChildren();
    if (!context?.path || !Number.isFinite(context.bar) || context.bar < 1) {
      status.textContent = "Wybierz utwór i ustaw odtwarzanie za początkiem pierwszego taktu.";
      return;
    }
    status.textContent = "Sprawdzam tę klatkę…";
    const params = new URLSearchParams({ path: context.path, bar: context.bar });
    if (selectedKey) params.set("key", selectedKey);
    if (layer.value) params.set("hide", layer.value);
    try {
      const read = fetch(`/editor/inspect?${params}`).then(async res => {
        const data = await res.json();
        if (!res.ok) throw Error(data.error);
        return data;
      });
      const baseline = layer.value ? fetch(`/editor/inspect?${new URLSearchParams(
        { path: context.path, bar: context.bar, ...(selectedKey ? { key: selectedKey } : {}) })}`)
        .then(res => res.ok ? res.json() : null) : Promise.resolve(null);
      const [data, original] = await Promise.all([read, baseline]);
      if (request !== requestNo) return;
      fixture.replaceChildren(...data.fixtures.map(f => new Option(name(f), f.key)));
      fixture.value = selectedKey = data.key;
      const source = [...data.trace].reverse().find(row => row.changes.intensity);
      status.textContent = `${context.time(data.bar)} · jasność ${percent(data.fixture.intensity)}`
        + (original ? ` · pełny pokaz ${percent(original.fixture.intensity)}` : "")
        + (source ? ` · ostatnia zmiana jasności: ${source.label}` : " · brak zmiany jasności w tej klatce");
      for (const f of data.fixtures) {
        const light = data.scene[f.key];
        const button = document.createElement("button");
        button.type = "button";
        button.setAttribute("aria-pressed", String(f.key === data.key));
        const swatch = document.createElement("i");
        swatch.style.backgroundColor = rgb(light.color);
        swatch.style.opacity = Math.max(.07, light.intensity);
        button.append(swatch, `${name(f)} · ${percent(light.intensity)}`);
        button.onclick = () => { selectedKey = f.key; load(); };
        scene.append(button);
      }
      for (const row of data.trace) {
        const li = document.createElement("li");
        const details = Object.entries(row.changes).map(([field, [a, b]]) =>
          `${fields[field]} ${value(field, a)} → ${value(field, b)}`).join(", ");
        li.textContent = `${row.label}${row.start == null ? "" : ` · od ${context.time(row.start)}`}`
          + `${effects[row.effect] ? ` · ${effects[row.effect]}` : ""} (${details})`;
        trace.append(li);
      }
    } catch (error) {
      if (request === requestNo) status.textContent = error.message || "Nie udało się odczytać klatki.";
    }
  }
  const open = key => {
    context = window.LDInspectorContext?.();
    if (key) selectedKey = key;
    if (!dialog.open) dialog.showModal();
    load();
  };
  launch.onclick = () => open();
  document.querySelector("#view")?.addEventListener("click", event => {
    if (!event.shiftKey) return;
    const key = window.LDInspectorContext?.()?.fixtureAt?.(event.clientX, event.clientY);
    if (key) open(key);
  });
  fixture.onchange = () => { selectedKey = fixture.value; load(); };
  layer.onchange = load;
  dialog.querySelector("[data-refresh]").onclick = () => { context = window.LDInspectorContext?.(); load(); };
  dialog.addEventListener("close", () => ++requestNo);
});
