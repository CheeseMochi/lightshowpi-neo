// The Matrix tab: name a song's sections, give each name an animation for the
// LED grid, preview it with the show's own LED code and send it to the Pi.
// Section edits (split, merge, move, rename) and checks run on the server
// (research/lspcompose/matrixshow.py); this file keeps the page state and draws.
// Uses $, S, api, toast and esc from index.html and LedView from ledview.js.
'use strict';
const MatrixView = (() => {
  const STEPS = ['beat', 'fps'], FITS = ['fit', 'crop', 'stretch'];
  const DEFAULT = { animation: '', step: 'beat', beats_per_frame: 1, fps: 8, accent: 0, fit: 'fit' };
  const BAND = 34;                  // height of the sections band on the timeline
  const GRAB = 5;                   // px from a boundary that starts a drag

  let st = null;                    // GET /api/matrix/<song>
  let sel = 0;                      // selected section
  let preview = null;               // decoded preview frames for the grid
  let previewKey = '';
  let drag = null;                  // {index, x} while moving a boundary
  let saveTimer = null;
  let dirty = false;                // settings changed but not sent yet
  let saving = Promise.resolve();   // the last save sent

  const song = () => $('mxsong').value;
  const audio = () => $('mxaudio');
  const duration = () => (st ? st.analysis.duration : 1);
  const ends = () => st.doc.sections.map((s, i) => i + 1 < st.doc.sections.length
    ? st.doc.sections[i + 1].start : duration());
  const names = () => [...new Set(st.doc.sections.map(s => s.name))];
  function colour(name) {
    let h = 0;
    for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
    return `hsl(${h},55%,42%)`;
  }

  // ---- loading and saving --------------------------------------------------------
  function songs() {
    const have = Object.keys((S && S.bundles) || {});
    const now = song();
    $('mxsong').innerHTML = have.map(n => `<option ${n === now ? 'selected' : ''}>${esc(n)}</option>`).join('');
    if (!have.length) $('mxstate').textContent = 'Build a song first (Build tab).';
  }
  async function load() {
    if (!song()) return;
    $('mxstate').textContent = 'analysing… (the first time takes a while)';
    try {
      set(await api('GET', `/api/matrix/${encodeURIComponent(song())}`));
      if (audio().dataset.song !== song()) {
        audio().src = st.audio; audio().dataset.song = song();
      }
      $('mxstate').textContent = st.saved ? '' : 'Sections from the analysis; nothing saved yet.';
    } catch (e) { $('mxstate').textContent = ''; toast(e.message, true); }
  }
  function set(state) {
    st = state;
    sel = Math.min(sel, st.doc.sections.length - 1);
    const grid = $('mxgrid').value;
    $('mxgrid').innerHTML = st.grids.map(g => `<option value="${esc(g.file)}" ${g.file === grid ? 'selected' : ''}>
      ${esc(g.file)} (${g.width} x ${g.height})${g.active ? ' · in the show' : g.template ? ' · template' : ''}</option>`).join('');
    if (!st.grids.length) $('mxgrid').innerHTML = '<option value="">no MATRIX LED config</option>';
    const variant = $('mxvariant').value;
    $('mxvariant').innerHTML = st.variants.map(v => `<option ${v === variant ? 'selected' : ''}>${esc(v)}</option>`).join('');
    renderSelected(); renderAssign(); drawTimeline();
  }
  async function edit(body) {
    try {
      await flush();               // the server edits its saved copy: send ours first
      set(await api('POST', `/api/matrix/${encodeURIComponent(song())}/edit`, body));
    } catch (e) { toast(e.message, true); }
  }
  function saveSoon() {            // settings changes: save after typing stops
    dirty = true;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => flush().catch(e => toast(e.message, true)), 400);
  }
  // Send unsaved changes now; resolves once the server has them (rejects if it refused them)
  function flush() {
    clearTimeout(saveTimer);
    if (dirty) {
      dirty = false;
      const name = song(), doc = JSON.parse(JSON.stringify(st.doc));
      saving = saving.catch(() => {}).then(() => api('PUT', `/api/matrix/${encodeURIComponent(name)}`, { doc }))
        .then(s => { if (st && st.song === name) { st.saved = s.saved; $('mxstate').textContent = 'saved'; } });
    }
    return saving;
  }

  // ---- settings: by section name, and a section's own -------------------------
  function options(o, attrs) {
    o = Object.assign({}, DEFAULT, o || {});
    const anim = `<select ${attrs} data-k="animation"><option value="">(normal pattern)</option>` +
      st.animations.filter(a => !a.error).map(a => `<option value="${esc(a.name)}" ${a.name === o.animation ? 'selected' : ''}>
        ${esc(a.name)} · ${a.frames} frame${a.frames === 1 ? '' : 's'}</option>`).join('') + '</select>';
    const choice = (k, list) => `<select ${attrs} data-k="${k}">` +
      list.map(v => `<option ${v === o[k] ? 'selected' : ''}>${v}</option>`).join('') + '</select>';
    const num = (k, size, title) => `<input ${attrs} data-k="${k}" size="${size}" value="${esc(o[k])}" title="${title}">`;
    return [anim, choice('step', STEPS), num('beats_per_frame', 4, 'beats per frame (step = beat)'),
            num('fps', 4, 'frames a second (step = fps)'), num('accent', 4, 'beat accent, 0 to 1'),
            choice('fit', FITS)];
  }
  function read(el) {
    const k = el.dataset.k, v = el.value;
    return ['beats_per_frame', 'fps', 'accent'].includes(k) ? Number(v) : v;
  }
  function renderAssign() {
    const tb = $('mxassign').querySelector('tbody');
    tb.innerHTML = names().map(n => `<tr><td><span class="tag" style="background:${colour(n)};color:#fff">${esc(n)}</span></td>` +
      options(st.doc.assign[n], `data-name="${esc(n)}"`).map(c => `<td>${c}</td>`).join('') + '</tr>').join('');
    tb.querySelectorAll('[data-name]').forEach(el => el.onchange = () => {
      const n = el.dataset.name;
      st.doc.assign[n] = Object.assign({}, DEFAULT, st.doc.assign[n] || {}, { [el.dataset.k]: read(el) });
      saveSoon(); drawTimeline();
    });
  }
  function renderSelected() {
    const s = st.doc.sections[sel], end = ends()[sel];
    $('mxsel').innerHTML = `Section ${sel + 1} of ${st.doc.sections.length} · ${s.start.toFixed(2)}–${end.toFixed(2)} s
      · name <input id="mxname" size="14" value="${esc(s.name)}" title="Enter to rename">
      <label class="chk"><input type="checkbox" id="mxonly"> rename this one only</label>
      <label class="chk"><input type="checkbox" id="mxown" ${s.own ? 'checked' : ''}> its own animation</label>
      <span id="mxownopts">${s.own ? options(s.own, 'data-own="1"').join(' ') : ''}</span>`;
    const name = $('mxname');
    const rename = () => {
      if (name.value.trim() && name.value.trim() !== s.name) {
        edit({ op: 'rename', index: sel, name: name.value, every: !$('mxonly').checked });
      }
    };
    name.onkeydown = (e) => { if (e.key === 'Enter') rename(); };
    $('mxown').onchange = () => {
      s.own = $('mxown').checked ? Object.assign({}, DEFAULT, st.doc.assign[s.name] || {}) : null;
      saveSoon(); renderSelected(); drawTimeline();
    };
    $('mxsel').querySelectorAll('[data-own]').forEach(el => el.onchange = () => {
      s.own[el.dataset.k] = read(el); saveSoon(); drawTimeline();
    });
  }

  // ---- the timeline ---------------------------------------------------------------
  const xOf = (t, w) => t / duration() * w;
  const tOf = (x, w) => Math.max(0, Math.min(duration(), x / w * duration()));
  function drawTimeline() {
    const c = $('mxtime');
    if (!st) return;
    const w = c.width = c.clientWidth || 900, h = c.height;
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#0f1526'; ctx.fillRect(0, 0, w, h);
    // loudness
    const e = st.analysis.energy, lo = Math.min(...e.db), hi = Math.max(...e.db);
    ctx.fillStyle = '#26304a'; ctx.beginPath(); ctx.moveTo(0, h);
    e.times.forEach((t, i) => ctx.lineTo(xOf(t, w), h - (e.db[i] - lo) / ((hi - lo) || 1) * (h - BAND - 6)));
    ctx.lineTo(w, h); ctx.fill();
    // beats
    ctx.fillStyle = '#3a4a7a';
    st.analysis.beats.forEach(b => ctx.fillRect(Math.round(xOf(b, w)), BAND, 1, 6));
    // sections
    const end = ends();
    st.doc.sections.forEach((s, i) => {
      const x0 = xOf(s.start, w), x1 = xOf(end[i], w);
      const o = s.own || st.doc.assign[s.name];
      ctx.fillStyle = colour(s.name); ctx.globalAlpha = o && o.animation ? 1 : .45;
      ctx.fillRect(x0, 0, x1 - x0 - 1, BAND); ctx.globalAlpha = 1;
      ctx.fillStyle = '#fff'; ctx.font = '12px system-ui';
      ctx.fillText((s.own ? '★ ' : '') + s.name, x0 + 4, 14, Math.max(0, x1 - x0 - 8));
      if (o && o.animation) ctx.fillText(o.animation.split('/').pop(), x0 + 4, 28, Math.max(0, x1 - x0 - 8));
      if (i === sel) { ctx.strokeStyle = '#ffd36b'; ctx.lineWidth = 2; ctx.strokeRect(x0 + 1, 1, x1 - x0 - 3, BAND - 2); }
    });
    if (drag) { ctx.fillStyle = '#ffd36b'; ctx.fillRect(drag.x - 1, 0, 2, h); }
    // playhead
    ctx.fillStyle = '#fff'; ctx.fillRect(Math.round(xOf(audio().currentTime || 0, w)), 0, 1, h);
  }
  function boundaryNear(x, w) {
    for (let i = 1; i < st.doc.sections.length; i++) {
      if (Math.abs(xOf(st.doc.sections[i].start, w) - x) <= GRAB) return i;
    }
    return -1;
  }
  const canvasX = (e) => e.clientX - $('mxtime').getBoundingClientRect().left;
  $('mxtime').onmousedown = (e) => {
    if (!st) return;
    const w = $('mxtime').clientWidth, x = canvasX(e), b = boundaryNear(x, w);
    if (b > 0) { drag = { index: b, x }; return; }
    const t = tOf(x, w);
    if (e.offsetY <= BAND) {
      const end = ends();
      sel = st.doc.sections.findIndex((s, i) => s.start <= t && t < end[i]);
      if (sel < 0) sel = st.doc.sections.length - 1;
      renderSelected();
    } else {
      audio().currentTime = t;
    }
    drawTimeline();
  };
  $('mxtime').onmousemove = (e) => {
    if (!st) return;
    const w = $('mxtime').clientWidth, x = canvasX(e);
    $('mxtime').style.cursor = drag || boundaryNear(x, w) > 0 ? 'ew-resize' : (e.offsetY <= BAND ? 'pointer' : 'text');
    if (drag) { drag.x = x; drawTimeline(); }
  };
  window.addEventListener('mouseup', () => {
    if (!drag) return;
    const d = drag; drag = null;
    edit({ op: 'move', index: d.index, time: tOf(d.x, $('mxtime').clientWidth), snap: $('mxsnap').value });
  });

  // ---- preview of the grid ------------------------------------------------------
  async function drawPreview() {
    const file = $('mxgrid').value;
    if (!file) return toast('Pick a MATRIX LED config (LED configs are read from the Compare tab\'s folder)', true);
    $('mxwarn').textContent = ''; $('mxpreview').disabled = true; $('mxpreview').textContent = 'drawing…';
    try {
      await flush();               // the server draws what it has saved
      const key = JSON.stringify(st.doc);
      const r = await fetch(`/api/matrix/${encodeURIComponent(song())}/preview`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ file, variant: $('mxvariant').value, overrides: LedView.tried(file) }) });
      if (!r.ok) {
        const d = (await r.json().catch(() => ({}))).detail;
        throw new Error(typeof d === 'string' ? d : JSON.stringify(d || r.status));
      }
      const head = LedView.decode(await r.arrayBuffer());
      $('mxwarn').innerHTML = head.warnings.map(w => `<div>${esc(w)}</div>`).join('');
      preview = head.leds[0] || null;
      previewKey = key;
      if (preview) {
        const c = $('mxgridview');
        preview.cell = Math.max(6, Math.min(24, Math.floor(($('tab-matrix').clientWidth || 900) / 2 / preview.width)));
        c.width = preview.width * preview.cell; c.height = preview.height * preview.cell;
        preview.last = -2;
      }
    } catch (e) { $('mxwarn').textContent = e.message; }
    $('mxpreview').disabled = false; $('mxpreview').textContent = 'Draw preview';
  }
  function tick() {
    requestAnimationFrame(tick);
    if (!st || !$('tab-matrix').classList.contains('on')) return;
    drawTimeline();
    $('mxstale').style.display = preview && previewKey !== JSON.stringify(st.doc) ? '' : 'none';
    if (!preview) return;
    const i = LedView.frameAt(preview.times, (audio().currentTime || 0) + 1e-4);
    if (i === preview.last) return;
    preview.last = i;
    LedView.paint($('mxgridview').getContext('2d'), preview, i, preview.width, preview.cell);
    GridLink.offer($('mxgrid').value, preview, i);
  }

  // ---- buttons --------------------------------------------------------------------
  $('mxsong').onchange = async () => {
    try { await flush(); } catch (e) { toast(e.message, true); }   // saves to the song it was for
    preview = null; sel = 0; load();
  };
  $('mxsplit').onclick = () => edit({ op: 'split', time: audio().currentTime || 0, snap: $('mxsnap').value });
  $('mxmerge').onclick = () => edit({ op: 'merge', index: sel });
  $('mxreset').onclick = () => {
    if (confirm('Go back to the analysed sections? Names and section settings are lost; animations by name stay.')) {
      const assign = st ? st.doc.assign : {};
      edit({ op: 'reset' }).then(() => { st.doc.assign = assign; saveSoon(); renderAssign(); drawTimeline(); });
    }
  };
  $('mxpreview').onclick = drawPreview;
  $('mxpush').onclick = async () => {
    const file = $('mxgrid').value;
    if (!file) return toast('Pick the grid\'s LED config first', true);
    try {
      await flush();
      const r = await api('POST', '/api/pi/matrix-show', { song: song(), file, as_song: $('mxassong').value || null });
      toast(`Sent to ${r.song} on the Pi (${Math.round(r.size / 1024)} KB). Set matrix_show = True in the grid's LED config to play it.`);
    } catch (e) { toast(e.message, true); }
  };
  window.addEventListener('resize', drawTimeline);
  requestAnimationFrame(tick);

  // Called by index.html when the tab opens
  function open() {
    songs();
    if (song() && (!st || st.song !== song())) load();
  }
  return { open };
})();
