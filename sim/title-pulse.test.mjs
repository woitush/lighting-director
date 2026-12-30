import { test } from "node:test";
import assert from "node:assert/strict";
import { titlePulse } from "./title-pulse.js";

test("pulse only on consecutive beats and never during pause or jumps", () => {
  const classes = new Set();
  const listeners = {};
  const preference = { matches: false };
  const originals = { document: globalThis.document, matchMedia: globalThis.matchMedia };
  globalThis.matchMedia = () => preference;
  globalThis.document = { hidden: false };
  try {
    const update = titlePulse({
      classList: { add: name => classes.add(name), remove: name => classes.delete(name), contains: name => classes.has(name) },
      addEventListener: (event, listener) => { listeners[event] = listener; },
    });
    update(4.10, true);
    update(4.26, true);
    assert.ok(classes.has("beat"));
    listeners.animationend();
    assert.ok(!classes.has("beat"));
    update(8.7, true);
    assert.ok(!classes.has("beat"));
    update(8.75, true);
    assert.ok(classes.has("beat"));
    update(8.76, false);
    assert.ok(!classes.has("beat"));
    preference.matches = true;
    update(9.0, true);
    update(9.25, true);
    assert.ok(!classes.has("beat"));
  } finally {
    Object.assign(globalThis, originals);
  }
});
