// One composited tick on the beat, driven by the existing playback clock.
export function titlePulse(marker) {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let beat;
  marker.addEventListener("animationend", () => marker.classList.remove("beat"));
  return (bar, playing) => {
    if (!playing || !Number.isFinite(bar) || bar < 1 || reduced.matches || document.hidden) {
      beat = undefined;
      if (marker.classList.contains("beat")) marker.classList.remove("beat");
      return;
    }
    const current = Math.floor((bar - 1) * 4 + 0.0001);
    if (beat === undefined || Math.abs(current - beat) > 1) {
      beat = current;
      return;
    }
    if (current === beat) return;
    beat = current;
    marker.classList.add("beat");
  };
}
