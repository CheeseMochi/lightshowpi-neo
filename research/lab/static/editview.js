// The Edit tab: a song's sequence as a timeline (time left to right, channels top to
// bottom) to paint, select, copy, move and play through, then save as a new variant.
// The model is editcore.js; checks, the relay fix and saving run on the server.
// Uses $, S, api, toast, esc and refresh from index.html.
'use strict';
const EditView = (() => {
  const E = EditCore;
  const LABEL_W = 150, BAND = 20, TICKS = 6, ROW_H = 26;
  const GAMMA = (v) => Math.round(255 * Math.pow(v / 255, 1 / 2.2));

  let d = null;                     // GET /api/edit/<song>
  let m = null;                     // EditCore.Model
  let saved = 0;                    // model version last saved (or loaded)
  let pps = 40;                     // pixels per second
  let t0 = 0;                       // time at the left edge
  let tool = 'paint';
  let sel = null;                   // {r0, r1, c0, c1}, rows end-exclusive
  let clip = null;                  // copied cells
  let drag = null;                  // what the mouse is doing
  let problems = [], checkedVersion = -1, scheduledVersion = -1, checkTimer = null;
  let drawn = '';                   // what the base canvas shows

  const audio = () => $('edaudio');
  const song = () => $('edsong').value;
  const dirty = () => m && m.version !== saved;
  const typing = () => ['INPUT', 'SELECT', 'TEXTAREA'].includes((document.activeElement || {}).tagName)
    && document.activeElement.type !== 'range' && document.activeElement.type !== 'checkbox';
  const points = () => E.grid(d.beats, $('edsnap').value);
  const width = () => $('edwrap').clientWidth || 1000;
  const xOf = (t) => LABEL_W + (t - t0) * pps;
  const tOf = (x) => t0 + (x - LABEL_W) / pps;
  const top = () => BAND + TICKS;
  const chanAt = (y) => Math.floor((y - top()) / ROW_H);
  const visible = () => (width() - LABEL_W) / pps;
  function colour(name) {
    let h = 0;
    for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) % 360;
    return `hsl(${h},45%,30%)`;
  }

  // ---- loading ------------------------------------------------------------------
  function songs() {
    const have = Object.keys((S && S.bundles) || {}), now = song();
    $('edsong').innerHTML = have.map(n => `<option ${n === now ? 'selected' : ''}>${esc(n)}</option>`).join('');
    sources();
  }
  function sources(list) {
    const b = S && S.bundles[song()];
    const built = list ? list.built : b ? b.variants.filter(v => !(v.recipe && v.recipe.base === 'edit')).map(v => v.name) : [];
    const mine = list ? list.edits.map(e => e.name) : b ? b.variants.filter(v => v.recipe && v.recipe.base === 'edit').map(v => v.name) : [];
    const now = $('edsource').value;
    $('edsource').innerHTML = '<option value="">(blank)</option>'
      + (mine.length ? '<optgroup label="Your edits">' + mine.map(n => `<option ${n === now ? 'selected' : ''}>${esc(n)}</option>`).join('') + '</optgroup>' : '')
      + '<optgroup label="Built variants">' + built.map(n => `<option ${n === now ? 'selected' : ''}>${esc(n)}</option>`).join('') + '</optgroup>';
  }
  async function load() {
    if (!song()) return toast('Build a song first (Build tab)', true);
    if (dirty() && !confirm('Your changes are not saved. Load anyway?')) return;
    const source = $('edsource').value;
    $('edstate').textContent = 'loading…';
    try {
      d = await api('GET', `/api/edit/${encodeURIComponent(song())}?` + (source ? `source=${encodeURIComponent(source)}` : 'blank=true'));
      m = new E.Model(d.rows, d.channels.length, E.fromBase64(d.values), d.brightness_range,
                      d.channels.map(c => c.dimmable));
      saved = m.version; sel = null; problems = []; checkedVersion = -1; scheduledVersion = -1; drawn = '';
      $('edlevel').max = String(d.brightness_range);
      if (Number($('edlevel').value) > d.brightness_range) $('edlevel').value = String(d.brightness_range);
      $('edlevelv').textContent = $('edlevel').value;
      if (audio().dataset.song !== d.song) { audio().src = d.audio; audio().dataset.song = d.song; }
      sources(d);
      $('edtitle').value = ''; $('edname').value = source && d.edits.some(e => e.name === source) ? source : '';
      $('edstate').textContent = `${d.rows} rows of ${(d.row_s * 1000).toFixed(3)} ms · ${d.channels.length} channels`
        + ` · relays ${d.relays || '?'}: on and off at least ${(d.min_on * d.row_s * 1000).toFixed(0)}/${(d.min_off * d.row_s * 1000).toFixed(0)} ms`;
      sizeCanvas(); lamps();
    } catch (e) { $('edstate').textContent = ''; toast(e.message, true); }
  }

  // ---- drawing --------------------------------------------------------------------
  function sizeCanvas() {
    const h = top() + d.channels.length * ROW_H + 2;
    for (const id of ['edbase', 'edover']) { $(id).width = width(); $(id).height = h; }
    $('edwrap').style.height = h + 'px';
    drawn = '';
  }
  function drawBase() {
    const key = [m.version, t0, pps, width(), problems.length, checkedVersion, $('edsnap').value].join();
    if (key === drawn) return;
    drawn = key;
    const c = $('edbase'), ctx = c.getContext('2d'), w = c.width, h = c.height, rows = d.channels.length;
    const tEnd = tOf(w);
    ctx.fillStyle = '#0b1020'; ctx.fillRect(0, 0, w, h);
    // sections
    d.sections.forEach((s, i) => {
      const end = i + 1 < d.sections.length ? d.sections[i + 1].start : d.duration;
      if (end < t0 || s.start > tEnd) return;
      const x0 = Math.max(LABEL_W, xOf(s.start)), x1 = Math.min(w, xOf(end));
      ctx.fillStyle = colour(s.name); ctx.fillRect(x0, 0, x1 - x0 - 1, BAND);
      ctx.fillStyle = '#e8ecf4'; ctx.font = '12px system-ui';
      ctx.fillText(s.name, x0 + 4, 14, Math.max(0, x1 - x0 - 8));
    });
    // channel rows
    for (let ch = 0; ch < rows; ch++) {
      const y = top() + ch * ROW_H, info = d.channels[ch];
      ctx.fillStyle = info.dead ? '#090c16' : ch % 2 ? '#10172a' : '#121a30';
      ctx.fillRect(LABEL_W, y, w - LABEL_W, ROW_H - 1);
    }
    // loudness behind the channels
    const e = d.energy, lo = Math.min(...e.db), hi = Math.max(...e.db), area = rows * ROW_H;
    ctx.fillStyle = 'rgba(138,147,168,.10)'; ctx.beginPath(); ctx.moveTo(LABEL_W, top() + area);
    e.times.forEach((t, i) => { if (t >= t0 - 1 && t <= tEnd + 1) ctx.lineTo(xOf(t), top() + area - (e.db[i] - lo) / ((hi - lo) || 1) * area); });
    ctx.lineTo(w, top() + area); ctx.fill();
    // beats (and the snap grid when it is wide enough to see)
    const grid = points();
    ctx.fillStyle = '#3a4a7a';
    d.beats.forEach(b => { if (b >= t0 && b <= tEnd) ctx.fillRect(Math.round(xOf(b)), BAND, 1, TICKS); });
    if (grid && pps * (d.beats.length > 1 ? (d.beats[1] - d.beats[0]) : 1) / ($('edsnap').value === 'quarter' ? 4 : $('edsnap').value === 'half' ? 2 : 1) >= 6) {
      ctx.fillStyle = 'rgba(58,74,122,.35)';
      grid.forEach(g => { if (g >= t0 && g <= tEnd) ctx.fillRect(Math.round(xOf(g)), top(), 1, area); });
    }
    // the sequence
    const r0 = Math.max(0, E.rowOf(t0, d.row_s)), r1 = Math.min(d.rows, E.rowOf(tEnd, d.row_s) + 2);
    for (let ch = 0; ch < rows; ch++) {
      const y = top() + ch * ROW_H + 3, dim = d.channels[ch].dimmable;
      for (const [s, en, v] of m.runs(ch, r0, r1)) {
        const x0 = Math.max(LABEL_W, xOf(E.timeOf(s, d.row_s))), x1 = Math.min(w, xOf(E.timeOf(en, d.row_s)));
        if (x1 <= x0) continue;
        const g = GAMMA(v);
        ctx.fillStyle = dim ? `rgb(${g},${Math.round(g * .83)},${Math.round(g * .42)})`
          : (v > d.brightness_range / 2 ? '#ffd36b' : '#5a4a20');
        ctx.fillRect(x0, y, Math.max(1, x1 - x0), ROW_H - 7);
      }
    }
    // relay problems
    ctx.strokeStyle = '#ff5c5c'; ctx.lineWidth = 2;
    for (const p of problems) {
      const x0 = xOf(E.timeOf(p.start, d.row_s)), x1 = xOf(E.timeOf(p.end, d.row_s));
      if (x1 < LABEL_W || x0 > w) continue;
      const y = top() + p.channel * ROW_H + 1;
      ctx.strokeRect(Math.max(LABEL_W, x0 - 2), y, Math.max(4, x1 - x0 + 4), ROW_H - 3);
    }
    // labels on top, so they never scroll away
    ctx.fillStyle = '#0b1020'; ctx.fillRect(0, 0, LABEL_W, h);
    for (let ch = 0; ch < rows; ch++) {
      // the light's name (else its group) and, under it, its FFT band or always on/off
      const info = d.channels[ch], y = top() + ch * ROW_H;
      ctx.font = '12px system-ui';
      ctx.fillStyle = info.dead || info.always_on ? '#56607a' : '#e8ecf4';
      ctx.fillText(`${ch + 1} ${info.dimmable ? '◐' : '○'} ${info.name || info.group || ''}`,
                   4, info.note ? y + 12 : y + 16, LABEL_W - 8);
      if (info.note) {
        ctx.font = '10px system-ui'; ctx.fillStyle = '#8a93a8';
        ctx.fillText(info.note, 16, y + 23, LABEL_W - 20);
      }
    }
    ctx.font = '12px system-ui';
    ctx.fillStyle = '#8a93a8'; ctx.fillText(fmt(t0), 4, 14);
  }
  const fmt = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;
  function drawOver() {
    const c = $('edover'), ctx = c.getContext('2d'), w = c.width, h = c.height;
    ctx.clearRect(0, 0, w, h);
    const box = (s, colourFill, colourLine) => {
      const x0 = Math.max(LABEL_W, xOf(E.timeOf(s.r0, d.row_s))), x1 = Math.min(w, xOf(E.timeOf(s.r1, d.row_s)));
      const y0 = top() + Math.min(s.c0, s.c1) * ROW_H, y1 = top() + (Math.max(s.c0, s.c1) + 1) * ROW_H;
      if (x1 <= x0) return;
      ctx.fillStyle = colourFill; ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
      ctx.strokeStyle = colourLine; ctx.lineWidth = 1; ctx.strokeRect(x0 + .5, y0 + .5, x1 - x0 - 1, y1 - y0 - 1);
    };
    if (sel) box(sel, 'rgba(107,132,211,.18)', '#6b84d3');
    if (drag && drag.kind !== 'select' && drag.span) box(drag.span, tool === 'erase' ? 'rgba(255,128,128,.25)' : 'rgba(255,211,107,.3)', '#ffd36b');
    const x = xOf(audio().currentTime || 0);
    if (x >= LABEL_W && x <= w) { ctx.fillStyle = '#fff'; ctx.fillRect(Math.round(x), 0, 1, h); }
  }
  function lamps() {
    const r = Math.min(d.rows - 1, E.rowOf(audio().currentTime || 0, d.row_s));
    if (!$('edlamps').children.length || $('edlamps').children.length !== d.channels.length) {
      $('edlamps').innerHTML = d.channels.map((c, i) => `<span class="lamp" title="channel ${i + 1}">${i + 1}</span>`).join('');
    }
    [...$('edlamps').children].forEach((el, ch) => {
      const v = m.at(r, ch), on = d.channels[ch].dimmable ? v > 0 : v > d.brightness_range / 2;
      const g = d.channels[ch].dimmable ? GAMMA(v) : (on ? 255 : 0);
      el.style.background = on ? `rgb(${g},${Math.round(g * .83)},${Math.round(g * .42)})` : '#1d2640';
      el.style.color = on && g > 120 ? '#000' : '#8a93a8';
    });
  }

  // ---- mouse --------------------------------------------------------------------
  const pos = (e) => { const r = $('edover').getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  // The rows a click at time t paints: the snap cell around t (one row with 'row')
  function cellAt(t) {
    const g = points();
    if (!g) { const r = E.rowOf(t, d.row_s); return [r, r + 1]; }
    let i = g.findIndex(p => p > t);
    if (i < 0) { const r = E.rowOf(t, d.row_s); return [r, r + 1]; }      // past the last beat
    const a = i > 0 ? g[i - 1] : 0;
    return [E.snapRow(a, d.row_s, null), E.snapRow(g[i], d.row_s, null)];
  }
  function spanFrom(a, b) {        // two mouse points -> rows and channels
    const ca = Math.max(0, Math.min(d.channels.length - 1, chanAt(a.y)));
    const cb = Math.max(0, Math.min(d.channels.length - 1, chanAt(b.y)));
    let r0, r1;
    if (Math.abs(b.x - a.x) < 3) [r0, r1] = cellAt(tOf(a.x));
    else {
      const g = points(), ta = tOf(Math.min(a.x, b.x)), tb = tOf(Math.max(a.x, b.x));
      r0 = E.snapRow(ta, d.row_s, g); r1 = E.snapRow(tb, d.row_s, g);
      if (r1 <= r0) [r0, r1] = cellAt(ta);
    }
    return { r0: Math.max(0, r0), r1: Math.min(d.rows, r1), c0: Math.min(ca, cb), c1: Math.max(ca, cb) };
  }
  $('edover').onmousedown = (e) => {
    if (!m) return;
    const p = pos(e);
    if (p.y < top() || p.x < LABEL_W) {         // the top bands and labels: move the playhead
      if (p.x >= LABEL_W) audio().currentTime = Math.max(0, tOf(p.x));
      return;
    }
    drag = { kind: tool, from: p, span: spanFrom(p, p) };
    if (tool === 'select' && sel && insideSel(p) && !e.shiftKey) drag = { kind: 'moving', from: p, start: sel };
    e.preventDefault();
  };
  function insideSel(p) {
    const r = E.rowOf(tOf(p.x), d.row_s), c = chanAt(p.y);
    return r >= sel.r0 && r < sel.r1 && c >= sel.c0 && c <= sel.c1;
  }
  window.addEventListener('mousemove', (e) => {
    if (!drag) return;
    const p = pos(e);
    if (drag.kind === 'moving') {
      drag.dRows = E.snapRow(tOf(p.x), d.row_s, points()) - E.snapRow(tOf(drag.from.x), d.row_s, points());
      drag.dChans = chanAt(p.y) - chanAt(drag.from.y);
      const s = drag.start;
      sel = { r0: s.r0 + drag.dRows, r1: s.r1 + drag.dRows, c0: s.c0 + drag.dChans, c1: s.c1 + drag.dChans };
    } else {
      drag.span = spanFrom(drag.from, p);
      if (drag.kind === 'select') sel = drag.span;
    }
  });
  window.addEventListener('mouseup', () => {
    if (!drag) return;
    const g = drag; drag = null;
    if (g.kind === 'paint' || g.kind === 'erase') {
      m.fill(g.span.c0, g.span.c1, g.span.r0, g.span.r1, g.kind === 'erase' ? 0 : Number($('edlevel').value));
    } else if (g.kind === 'moving') {
      sel = (g.dRows || g.dChans) ? m.move(g.start, g.dRows || 0, g.dChans || 0) : g.start;
    } else if (g.kind === 'select' && g.span.r1 <= g.span.r0) sel = null;
  });
  $('edover').addEventListener('wheel', (e) => {
    if (!m) return;
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) zoom(e.deltaY < 0 ? 1.25 : 0.8, tOf(pos(e).x));
    else scrollTo(t0 + (e.deltaX || e.deltaY) / pps);
  }, { passive: false });
  function zoom(f, at) {
    at = at === undefined ? t0 + visible() / 2 : at;
    const nx = xOf(at);
    pps = Math.max(2, Math.min(800, pps * f));
    scrollTo(at - (nx - LABEL_W) / pps);
  }
  function scrollTo(t) {
    t0 = Math.max(0, Math.min(Math.max(0, d.duration - visible() * 0.9), t));
    $('edscroll').value = String(Math.round(t0 / Math.max(1e-6, d.duration) * 1000));
  }
  $('edscroll').oninput = () => { if (d) scrollTo(Number($('edscroll').value) / 1000 * d.duration); };
  $('edzoomin').onclick = () => d && zoom(1.5);
  $('edzoomout').onclick = () => d && zoom(1 / 1.5);

  // ---- keys and buttons -----------------------------------------------------------
  function setTool(t) {
    tool = t;
    ['paint', 'erase', 'select'].forEach(x => $('edtool-' + x).classList.toggle('sel', x === t));
  }
  ['paint', 'erase', 'select'].forEach(t => { $('edtool-' + t).onclick = () => setTool(t); });
  function stepRows() {                 // one snap step, for the arrow keys
    const g = points();
    if (!g || g.length < 2) return 1;
    const r = E.rowOf(audio().currentTime || 0, d.row_s);
    const i = Math.max(1, g.findIndex(p => p > E.timeOf(r, d.row_s)));
    return Math.max(1, Math.round((g[Math.min(i, g.length - 1)] - g[i - 1]) / d.row_s));
  }
  function pasteHere() {
    if (!clip) return toast('Copy something first (select, then ⌘C)', true);
    const r = E.snapRow(audio().currentTime || 0, d.row_s, points());
    const c = sel ? sel.c0 : 0;
    m.paste(clip, r, c);
    sel = { r0: r, r1: Math.min(d.rows, r + clip.rows), c0: c, c1: Math.min(d.channels.length - 1, c + clip.chans - 1) };
  }
  document.addEventListener('keydown', (e) => {
    if (!m || !$('tab-edit').classList.contains('on') || typing()) return;
    // a clicked button keeps the focus, and Space would press it again
    if ((document.activeElement || {}).tagName === 'BUTTON') document.activeElement.blur();
    const cmd = e.metaKey || e.ctrlKey, k = e.key.toLowerCase();
    if (cmd && k === 'z') { e.shiftKey ? m.redo() : m.undo(); e.preventDefault(); }
    else if (cmd && k === 'y') { m.redo(); e.preventDefault(); }
    else if (cmd && k === 'c' && sel) { clip = m.copy(sel); toast(`Copied ${clip.rows} rows x ${clip.chans} channels`); e.preventDefault(); }
    else if (cmd && k === 'x' && sel) { clip = m.copy(sel); m.clear(sel); e.preventDefault(); }
    else if (cmd && k === 'v') { pasteHere(); e.preventDefault(); }
    else if ((k === 'delete' || k === 'backspace') && sel) { m.clear(sel); e.preventDefault(); }
    else if (k === 'escape') sel = null;
    else if (k === ' ' && document.activeElement !== audio()) { audio().paused ? audio().play() : audio().pause(); e.preventDefault(); }
    else if (sel && k.startsWith('arrow')) {
      const dr = k === 'arrowleft' ? -stepRows() : k === 'arrowright' ? stepRows() : 0;
      const dc = k === 'arrowup' ? -1 : k === 'arrowdown' ? 1 : 0;
      sel = m.move(sel, dr, dc); e.preventDefault();
    } else if (!cmd && k === 'p') setTool('paint');
    else if (!cmd && k === 'e') setTool('erase');
    else if (!cmd && k === 's') setTool('select');
  });
  $('edundo').onclick = () => m && m.undo();
  $('edredo').onclick = () => m && m.redo();
  $('edlevel').oninput = () => { $('edlevelv').textContent = $('edlevel').value; };
  $('edload').onclick = load;
  $('edsong').onchange = () => { sources(); };
  $('edsnap').onchange = () => { drawn = ''; };

  // ---- relay checks ---------------------------------------------------------------
  async function check() {
    const version = m.version, song = d.song;
    scheduledVersion = -1;
    try {
      const r = await api('POST', `/api/edit/${encodeURIComponent(song)}/check`, { values: E.toBase64(m.v) });
      if (!m || d.song !== song || m.version !== version) return;
      problems = r.problems; checkedVersion = version; drawn = '';
      $('edproblems').innerHTML = problems.length
        ? `<span class="bad">${problems.length} relay limit problem${problems.length === 1 ? '' : 's'}</span> (red boxes) <button id="ednext">Show next</button>`
        : '<span class="ok">relay limits OK</span>';
      if (problems.length) $('ednext').onclick = showNext;
    } catch (e) { checkedVersion = version; $('edproblems').textContent = e.message; }
  }
  function showNext() {
    const now = E.rowOf(t0 + visible() / 2, d.row_s);
    const p = problems.find(q => q.start > now + 1) || problems[0];
    scrollTo(E.timeOf(p.start, d.row_s) - visible() / 2);
  }
  $('edfix').onclick = async () => {
    if (!m) return;
    try {
      const r = await api('POST', `/api/edit/${encodeURIComponent(d.song)}/fix`, { values: E.toBase64(m.v) });
      if (!r.changed) return toast('Nothing to fix');
      m.replace(E.fromBase64(r.values));
      toast(`Fixed: ${r.changed} cells switched on or off on the relay channels (Undo puts them back)`);
    } catch (e) { toast(e.message, true); }
  };

  // ---- saving ---------------------------------------------------------------------
  async function save(replace) {
    const name = $('edname').value.trim();
    if (!name) return toast('Give the new variant a name', true);
    const body = { name, title: $('edtitle').value, source: d.source, values: E.toBase64(m.v), replace };
    const version = m.version;
    try {
      const r = await api('POST', `/api/edit/${encodeURIComponent(d.song)}/save`, body);
      saved = version;
      d.edits = r.edits; sources(d);
      toast(`Saved ${r.name}: it is in Compare and can be pushed to the Pi`);
      if (typeof refresh === 'function') refresh().catch(() => {});
    } catch (e) {
      if (!replace && /replace it\?/.test(e.message) && confirm(`${e.message}`)) return save(true);
      toast(e.message, true);
    }
  }
  $('edsave').onclick = () => m && save(false);
  window.addEventListener('beforeunload', (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });

  // ---- the loop -------------------------------------------------------------------
  function tick() {
    requestAnimationFrame(tick);
    if (!m || !$('tab-edit').classList.contains('on')) return;
    const t = audio().currentTime || 0;
    if ($('edloop').checked && sel && !audio().paused) {
      const a = E.timeOf(sel.r0, d.row_s), b = E.timeOf(sel.r1, d.row_s);
      if (t >= b || t < a - 0.25) audio().currentTime = a;
    }
    if (!audio().paused && (xOf(t) > width() - 40 || xOf(t) < LABEL_W)) scrollTo(t - visible() * 0.1);
    if (m.version !== checkedVersion && m.version !== scheduledVersion) {
      clearTimeout(checkTimer); checkTimer = setTimeout(check, 500); scheduledVersion = m.version;
    }
    $('edsaved').textContent = dirty() ? 'unsaved changes' : '';
    $('edundo').disabled = !m.undos.length; $('edredo').disabled = !m.redos.length;
    drawBase(); drawOver(); lamps();
  }
  window.addEventListener('resize', () => { if (d) sizeCanvas(); });
  requestAnimationFrame(tick);

  // Called by index.html when the tab opens
  function open() {
    songs();
    if (d) sizeCanvas();
  }
  return { open, dirty };
})();
