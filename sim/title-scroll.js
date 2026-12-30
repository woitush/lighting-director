// Only long titles travel. Measurements happen when the title, font or width changes.
export function titleScroll(view) {
  const text = view.querySelector(".title-scroll-text");
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  let animation, distance, scheduled = 0;

  function fit() {
    scheduled = 0;
    const overflow = view.getBoundingClientRect().width ? Math.ceil(text.scrollWidth - view.clientWidth) + 2 : 0;
    const travel = motion.matches || overflow <= 3 ? 0 : overflow;
    if (travel === distance) return;
    distance = travel;
    animation?.cancel();
    if (!travel) return;
    const move = Math.max(2200, travel * 1000 / 42);
    const pause = 1600;
    const half = move + pause;
    animation = text.animate([
      { transform: "translateX(0)", offset: 0 },
      { transform: "translateX(0)", offset: pause / (2 * half) },
      { transform: `translateX(-${travel}px)`, offset: 0.5 },
      { transform: `translateX(-${travel}px)`, offset: (half + pause) / (2 * half) },
      { transform: "translateX(0)", offset: 1 },
    ], { duration: 2 * half, iterations: Infinity, easing: "linear" });
  }

  function schedule() {
    if (!scheduled) scheduled = requestAnimationFrame(fit);
  }

  function update(value) {
    if (value === text.textContent) return;
    animation?.cancel();
    distance = undefined;
    text.textContent = value;
    view.title = value;
    schedule();
  }

  const observer = new ResizeObserver(schedule);
  observer.observe(view);
  observer.observe(text);
  motion.addEventListener("change", schedule);
  document.fonts?.ready.then(schedule);
  schedule();
  return update;
}
