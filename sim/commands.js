// How the pages give commands: in the order you gave them, each to the block and the track it was made for.
// No page here, only the rules (commands.test.mjs).

/** One after another: turn(fn) runs fn once everything given before it has ended, well or not. */
export function inTurn() {
  let last = Promise.resolve();
  const turn = fn => { const mine = last.then(fn); last = mine.catch(() => null); return mine; };
  turn.idle = () => last;
  return turn;
}

/** Answers may overtake each other: `const fresh = ask()` before the question; fresh() with its answer is false when
 *  the answer to a later question is here already. */
export function newestOnly() {
  let asked = 0, taken = 0;
  return () => { const mine = ++asked; return () => mine > taken && !!(taken = mine); };
}

/** A button that works while it is held. send("press" | "keepalive" | "release") answers {ok}; the release goes out only
 *  after its press was answered and the next press only after that release, so a late press can never light what you
 *  have already let go. Every press has its own "still holding" clock and takes it away with it. */
export function holding(send, { every = 200, refused = () => {} } = {}) {
  const turn = inTurn();
  let now = null;
  const stop = () => { if (now) { now.over = true; now.let(); now = null; } };
  const start = () => {
    if (now) return;
    const mine = now = { over: false };
    const letGo = new Promise(done => { mine.let = done; });
    return turn(async () => {
      if (mine.over) return;                       // let go before its turn came: nothing was lit
      const answer = await send("press");
      if (!answer?.ok) { if (now === mine) now = null; return refused(answer); }
      const clock = mine.over ? null : setInterval(() => send("keepalive"), every);
      await letGo;
      clearInterval(clock);
      await send("release");
    });
  };
  return { start, stop, held: () => !!now };
}

/** Recordings on their way to the program: each is kept until the program has answered it, and none is sent twice at
 *  once. send(one) says whether it was answered, or "refused"; flush() whether nothing is left, or "refused" when
 *  nothing is left but the program did not take one of them: that one is lost and nobody may say "saved". */
export function outbox(send) {
  const waiting = [], turn = inTurn();
  let lost = false;
  return {
    add: one => { waiting.push(one); },
    size: () => waiting.length,
    flush: () => turn(async () => {
      while (waiting.length) {
        const answer = await send(waiting[0]);
        if (!answer) return false;
        if (answer === "refused") lost = true;
        waiting.shift();
      }
      const ended = lost ? "refused" : true;
      lost = false;
      return ended;
    }),
  };
}

/** Where a track stands, in its own bars. While it plays the program says it exactly; on a pause the program's bar is
 *  a clock of the looks that goes on by itself, so the bar comes from the time in the track. */
export const barOf = (m, grid) => m.playing || !grid ? m.looks_bar : 1 + (m.t - grid.first_beat) * grid.bpm / 240;

/** What pressing a live button does: one that is switched on goes out, whichever way the buttons work now. */
export const pressDoes = (hold, way) => hold?.latched ? "release" : way === "click" ? "latch" : "hold";

/** What "Puść wszystko" would take off now, in words. Lasers muted for the evening are not among them: they stay. */
export function letsGo(status, live, names) {
  const holds = Object.entries(status?.holds || {}).filter(([, h]) => h.on).map(([name]) => names[name] || name);
  const muted = (status?.muted || []).some(g => g !== "lasers");
  return [...holds, ...(status?.quiet ? ["cisza"] : []), ...(muted ? ["wyciszenia"] : []), ...(live?.autoloop?.by_you ? ["loop"] : []),
    ...(status?.palette ? ["kolory"] : []), ...(status?.heads ? ["cel głów"] : []), ...(status?.master < 1 ? ["jasność z telefonu"] : []),
    ...(live?.preview ? ["podgląd głów"] : []), ...(live?.looks?.active || []).map(a => a.name)];
}

/** What still lights after "Program": held buttons and looks are not the panel's to put out. */
export function stillLit(status, looks, names) {
  const holds = Object.entries(status?.holds || {}).filter(([name, h]) => h.on && name !== "uv").map(([name]) => names[name] || name);
  return [...holds, ...(looks?.active || []).filter(a => !a.hidden).map(a => a.name)];
}
export const backToShow = lit => lit.length ? `Wróciło do pokazu. Dalej działa: ${lit.join(", ")}.` : "Wszystko wróciło do pokazu.";
