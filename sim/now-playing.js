const SECTION_LABEL = {
  intro: "Intro", groove: "Groove", break: "Przerwa", build: "Build-up", drop: "Drop", outro: "Outro",
};

function countdown(seconds, elapsed) {
  if (!Number.isFinite(seconds)) return null;
  const left = Math.max(0, Math.ceil(seconds - elapsed));
  return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
}

export function nowPlaying(visual, elapsed = 0) {
  const info = visual?.audience;
  const title = info?.title?.trim();
  if (!title || visual.control?.black === true || visual.laser_only === true) return null;
  const advance = info.playing ? Math.max(0, Math.min(1, elapsed)) : 0;
  const other = info.other?.trim();
  const next = info.next, section = next && Object.hasOwn(SECTION_LABEL, next.kind) ? SECTION_LABEL[next.kind] : "";
  const until = section && countdown(next.seconds, advance);
  return {
    title,
    other: other && other.toLocaleLowerCase("pl") !== title.toLocaleLowerCase("pl") ? other : "",
    next: until ? `${section} za ${until}` : "",
    remaining: countdown(info.remaining_s, advance) || "",
  };
}
