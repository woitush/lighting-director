// Reading a film's light in the browser. Paste the whole file into the page of the film (YouTube or any page with one
// <video>), then call film.info(), film.listen() and later film.heard(), await film.curve(from, to, step),
// await film.sheet(times), film.close(). Nothing is downloaded: it plays or seeks, measures and forgets.
// From the moment it is pasted nothing on the page makes a sound, adverts included.
globalThis.film = (() => {
  globalThis.film?.close();
  const hush = () => document.querySelectorAll('video,audio').forEach(m => { if (!m.muted) m.muted = true; });
  if (globalThis.document) {
    hush();
    for (const event of ['play', 'playing', 'volumechange', 'loadeddata']) document.addEventListener(event, hush, true);
  }
  const HUES = [[15, 'red'], [45, 'orange'], [70, 'yellow'], [165, 'green'], [200, 'cyan'], [260, 'blue'], [290, 'violet'], [345, 'pink'], [361, 'red']];
  const video = () => [...document.querySelectorAll('video')].sort((a, b) => b.videoWidth - a.videoWidth)[0];
  const clock = s => {
    const tenths = Math.round(s * 10), rest = tenths % 600;
    return `${Math.floor(tenths / 600)}:${String(Math.floor(rest / 10)).padStart(2, '0')}${rest % 10 ? '.' + rest % 10 : ''}`;
  };
  const seconds = t => typeof t === 'number' ? t : String(t).split(':').reduce((sum, part) => sum * 60 + Number(part), 0);
  const advert = () => !!document.querySelector('.ad-showing');

  async function seek(t) {
    const v = video();
    v.muted = true;
    v.pause();
    if (advert()) throw new Error('an advert is on: let it play to its end, then try again');
    if (Math.abs(v.currentTime - t) < 0.01 && v.readyState >= 2) return v;
    await new Promise((done, fail) => {
      const late = setTimeout(() => fail(new Error(`no picture at ${clock(t)} within 8 s`)), 8000);
      v.addEventListener('seeked', () => { clearTimeout(late); done(); }, { once: true });
      v.currentTime = t;
    });
    return v;
  }

  function pixels(v) {
    const c = document.createElement('canvas');
    c.width = 96; c.height = 54;
    const g = c.getContext('2d', { willReadFrequently: true });
    g.drawImage(v, 0, 0, 96, 54);
    return g.getImageData(0, 0, 96, 54).data;
  }

  // Light of one picture: brightness 0-100, how much of it is lit (%), and the colours of what is lit.
  function light(px) {
    const found = {};
    let sum = 0, lit = 0;
    for (let i = 0; i < px.length; i += 4) {
      const [r, gr, b] = [px[i], px[i + 1], px[i + 2]], top = Math.max(r, gr, b), low = Math.min(r, gr, b);
      sum += 0.299 * r + 0.587 * gr + 0.114 * b;
      if (top < 70) continue;
      lit++;
      let name = 'white';
      if ((top - low) / top > 0.35) {
        const d = top - low, h = top === r ? ((gr - b) / d + 6) % 6 : top === gr ? (b - r) / d + 2 : (r - gr) / d + 4;
        name = HUES.find(([edge]) => h * 60 < edge)[1];
      }
      found[name] = (found[name] || 0) + top;
    }
    const all = Object.values(found).reduce((a, b) => a + b, 0) || 1, n = px.length / 4;
    return { bright: Math.round(sum / n / 0.255) / 10, lit: Math.round(100 * lit / n),
      colours: Object.entries(found).sort((a, b) => b[1] - a[1]).filter(([, w]) => w > 0.15 * all).map(([k]) => k) };
  }

  // A film of a dark stage is dark all through: 100 is its own brightest moment.
  let ears = null;
  // The mean of what was heard in every second of the film; a second nobody heard is null.
  const perSecond = (sums, counts) => Array.from(sums, (s, n) => counts[n] ? s / counts[n] : null);
  const gaps = values => values.map((v, n) => v ?? values.slice(0, n).findLast(x => x !== null) ?? 0);

  const relative = values => { const top = Math.max(...values); return values.map(v => top ? Math.round(100 * v / top) : 0); };

  return {
    _: { clock, seconds, light, relative, perSecond, gaps },
    info() {
      const v = video();
      if (advert()) return { advert: true, left: clock(v.duration - v.currentTime), note: 'this is an advert, not the film: press skip when it shows, or wait' };
      return { advert: false, title: document.title, length: clock(v.duration), seconds: v.duration, picture: `${v.videoWidth}x${v.videoHeight}` };
    },
    // One line per moment: "1:32 41 60 blue white". Bright is measured against the brightest moment asked for, so ask
    // for the whole film first (step 2-3 s), then for single bars (step 0.1 s) to see the pace.
    async curve(from, to, step = 1) {
      const times = [], seen = [];
      for (let t = seconds(from), end = seconds(to); t < end; t += step) { times.push(t); seen.push(light(pixels(await seek(t)))); }
      const bright = relative(seen.map(l => l.bright));
      return 'time bright lit colours\n' + seen.map((l, n) => `${clock(times[n])} ${bright[n]} ${l.lit} ${l.colours.join(' ')}`).join('\n');
    },
    // Plays the film muted at `speed` and measures its bass; it stops by itself. Ask film.heard() now and then.
    async listen(from = 0, to = Infinity, speed = 4) {
      const v = video();
      if (advert()) throw new Error('an advert is on: let it play to its end, then try again');
      ears?.stop();
      hush();
      const a = seconds(from), b = Math.min(seconds(to), v.duration - 1.5), n = Math.ceil(b - a);
      await seek(a);
      const ctx = new AudioContext(), sums = new Float64Array(n), counts = new Float64Array(n);
      const low = new BiquadFilterNode(ctx, { type: 'lowpass', frequency: 120 }), tap = ctx.createScriptProcessor(4096, 1, 1);
      const before = v.playbackRate;
      const stop = () => {
        if (ears?.on) { ears.on = false; tap.onaudioprocess = null; v.pause(); v.playbackRate = before; ctx.close(); }
      };
      ears = { from: a, to: b, sums, counts, on: true, stop, at: () => v.currentTime };
      tap.onaudioprocess = event => {
        if (advert()) return;
        if (v.currentTime >= b) return stop();
        const at = Math.floor(v.currentTime - a), x = event.inputBuffer.getChannelData(0);
        if (v.paused || v.seeking || !(at >= 0 && at < n)) return;
        let sum = 0;
        for (const s of x) sum += s * s;
        sums[at] += Math.sqrt(sum / x.length); counts[at]++;
      };
      ctx.createMediaStreamSource(new MediaStream(v.captureStream().getAudioTracks())).connect(low).connect(tap).connect(ctx.destination);
      await ctx.resume();
      v.playbackRate = speed;
      await v.play();
      return `listening ${clock(a)}-${clock(b)}, about ${Math.ceil((b - a) / speed)} s`;
    },
    // Progress, and at the end the bass per second to save as it is and give to `python -m lightshow.agent match`.
    heard() {
      if (!ears) return 'call film.listen() first';
      if (ears.on) return `at ${clock(ears.at())} of ${clock(ears.to)}`;
      const got = perSecond(ears.sums, ears.counts), known = got.filter(v => v !== null).length;
      if (known < got.length * 0.8) return `heard only ${known} of ${got.length} s: listen again at a lower speed`;
      return JSON.stringify({ step: 1, from: ears.from, bass: relative(gaps(got)).join(' ') });
    },
    // Up to 20 pictures with their times over the page; take a screenshot afterwards.
    async sheet(times, columns = 4) {
      if (times.length > 20) throw new Error('at most 20 pictures at once');
      document.getElementById('film-sheet')?.remove();
      const c = document.createElement('canvas'), w = Math.floor(innerWidth / columns), v0 = video();
      const h = Math.round(w * v0.videoHeight / v0.videoWidth), g = c.getContext('2d');
      c.id = 'film-sheet';
      c.width = w * columns; c.height = h * Math.ceil(times.length / columns);
      c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;background:#000';
      for (const [n, t] of times.entries()) {
        const v = await seek(seconds(t)), x = n % columns * w, y = Math.floor(n / columns) * h;
        g.drawImage(v, x, y, w, h);
        g.fillStyle = '#000'; g.fillRect(x, y, 52, 18);
        g.fillStyle = '#fff'; g.font = '14px sans-serif'; g.fillText(clock(seconds(t)), x + 4, y + 14);
      }
      document.documentElement.append(c);
      return `${times.length} pictures, ${c.width}x${c.height}`;
    },
    close() { ears?.stop(); document.getElementById('film-sheet')?.remove(); video()?.pause(); },
  };
})();
