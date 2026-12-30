/** One local audio clock and a bounded stream of read-only 3D frames. */
export function localPreview(audio, { frame, draw, failed, playing, blocked, position = () => {} }) {
  let clip, request, shown, startTime, next = 0;

  function invalidate() {
    request?.abort();
    request = shown = null;
    next = 0;
  }

  function seek(t) {
    startTime = t;
    if (audio.readyState) audio.currentTime = t;
    position(t);
    invalidate();
  }

  audio.addEventListener("loadedmetadata", () => { if (clip) audio.currentTime = startTime; });
  for (const event of ["play", "pause", "ended"]) audio.addEventListener(event, () => playing(!audio.paused && !audio.ended));
  audio.addEventListener("error", () => { if (clip) failed("Nie można odczytać tego pliku audio."); });
  document.addEventListener("visibilitychange", () => { if (document.hidden && clip) audio.pause(); });

  return {
    set(window, src) {
      audio.pause();
      clip = window;
      if (clip) {
        if (audio.getAttribute("src") !== src) audio.src = src;
        seek(clip.from_s);
      } else {
        audio.removeAttribute("src");
        audio.load();
        invalidate();
      }
    },
    invalidate,
    pause: () => audio.pause(),
    async toggle() {
      if (!audio.paused) { audio.pause(); return; }
      if (!clip) return;
      if (blocked()) return failed("Zatrzymaj VirtualDJ, żeby odsłuchać fragment w Edycji.");
      if (audio.currentTime < clip.from_s || audio.currentTime >= clip.to_s) seek(clip.from_s);
      invalidate();
      failed("");
      try { await audio.play(); }
      catch (error) { if (clip && error.name !== "AbortError") failed("Przeglądarka nie może odtworzyć tego pliku. Podgląd 3D nadal jest dostępny."); }
    },
    async tick(loop) {
      if (!clip) return;
      if (!audio.paused && (audio.currentTime >= clip.to_s || blocked())) {
        if (!loop || blocked()) audio.pause();
        else if (!audio.seeking) seek(clip.from_s);
      }
      if (request || performance.now() < next) return;
      const t = audio.readyState ? audio.currentTime : startTime;
      const bar = clip.start + (clip.end - clip.start) * Math.max(0, Math.min(1, (t - clip.from_s) / (clip.to_s - clip.from_s)));
      const url = frame(Math.min(clip.end - 0.000001, bar));
      position(t);
      if (!url || shown === url) return;
      shown = url;
      next = performance.now() + 40;
      const task = request = new AbortController();
      const response = await fetch(url, { signal: AbortSignal.any([task.signal, AbortSignal.timeout(4000)]) }).catch(() => null);
      const data = await response?.json().catch(() => null);
      if (request !== task) return;
      request = null;
      if (response?.ok && data?.dmx) draw(data);
      else {
        audio.pause();
        failed(data?.error || "Nie udało się pobrać obrazu sceny. Odtwórz fragment ponownie.");
      }
    },
  };
}
