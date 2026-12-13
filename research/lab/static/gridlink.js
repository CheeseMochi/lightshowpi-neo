// The real-grid panel: drives the actual LED grid over sACN from this Mac
// (server: lab/grid.py). In "mirror" mode every frame the Compare tab's LED
// panel or the Matrix tab's preview draws for the chosen grid is posted to the
// server, newest first, so the lights follow the preview's player. Uses $, api,
// toast and esc from index.html and LedView for the configs and tried settings.
'use strict';
const GridLink = (() => {
  const KEY = 'lab-grid';
  let st = { mode: 'off', connected: false };   // /api/grid
  let sentOverrides = '';                         // the tried settings the grid was built with
  let pending = null, busy = false;               // newest frame waiting, one request at a time
  let lastLed = null, lastI = -2, checkedAt = 0, poll = null;
  let latest = null;                              // the newest drawn frame, sent or not

  function remembered() {
    try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; }
  }
  function remember() {
    try { localStorage.setItem(KEY, JSON.stringify({ file: $('gridfile').value, ip: $('gridip').value })); }
    catch (e) { /* private window: forget it */ }
  }

  // Grid configs: MATRIX over sACN, from the Compare tab's config folder
  function fill() {
    const names = LedView.grids(), now = $('gridfile').value || remembered().file || '';
    $('gridfile').innerHTML = names.length
      ? names.map(n => `<option ${n === now ? 'selected' : ''}>${esc(n)}</option>`).join('')
      : '<option value="">(no sACN MATRIX config in the folder)</option>';
  }

  function render() {
    document.querySelectorAll('#gridpanel [data-grid]').forEach(b =>
      b.classList.toggle('sel', b.dataset.grid === st.mode && (st.connected || st.mode === 'off')));
    const where = st.connected ? `${st.file} · ${st.width} x ${st.height} · ${st.address}` : 'not connected';
    const what = { off: 'off', mirror: 'mirroring the preview', check: 'wiring check', idle: 'idle screens' }[st.mode];
    $('gridstate').innerHTML = `${esc(where)} · <b>${esc(what)}</b>${st.step ? ' · ' + esc(st.step) : ''}`;
    clearInterval(poll); poll = null;
    if (st.mode === 'check' || st.mode === 'idle') poll = setInterval(refresh, 1000);
  }
  async function refresh() {
    try { st = await api('GET', '/api/grid'); } catch (e) { return; }
    render();
  }

  async function setMode(mode) {
    const file = $('gridfile').value;
    if (mode !== 'off' && !file) return toast('Pick the grid\'s LED config (MATRIX, sACN) first', true);
    remember();
    const overrides = LedView.tried(file);
    try {
      st = await api('POST', '/api/grid/mode', { mode, file, overrides, ip: $('gridip').value.trim() });
      sentOverrides = JSON.stringify(overrides);
      lastLed = null; lastI = -2;
    } catch (e) { toast(e.message, true); await refresh(); return; }
    render();
    // A paused player draws nothing new: send what is on screen now
    if (st.mode === 'mirror' && latest) offer(latest.file, latest.led, latest.i);
  }

  // ---- mirror -------------------------------------------------------------------
  function b64(bytes) {
    let s = '';
    for (let k = 0; k < bytes.length; k += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(k, k + 0x8000));
    return btoa(s);
  }
  async function pump() {
    if (busy || !pending) return;
    busy = true;
    const bytes = pending; pending = null;
    try {
      const r = await api('POST', '/api/grid/frame', { rgb: b64(bytes) });
      if (!r.sent) await refresh();             // stopped elsewhere (check done, server restarted)
    } catch (e) { $('gridstate').textContent = e.message; pending = null; }
    busy = false;
    pump();
  }
  // Frame i (-1 = nothing yet: dark) of a drawn LED, for LED config `file`
  function offer(file, led, i) {
    latest = { file, led, i };
    if (st.mode !== 'mirror' || !st.connected || file !== st.file) return;
    if (led === lastLed && i === lastI) return;
    const n = led.width * led.height * 3;
    if (led.width !== st.width || led.height !== st.height) return;
    // Tried settings changed (brightness, wiring): rebuild the grid's driver
    const t = performance.now();
    if (t - checkedAt > 500) {
      checkedAt = t;
      if (JSON.stringify(LedView.tried(file)) !== sentOverrides) { setMode('mirror'); return; }
    }
    lastLed = led; lastI = i;
    pending = i < 0 ? new Uint8Array(n) : led.rgb.subarray(i * n, (i + 1) * n);
    pump();
  }

  // The one panel moves to whichever tab shows it
  function place(tab) {
    const slot = $('gridslot-' + tab);
    if (slot) { slot.append($('gridpanel')); fill(); }
  }

  document.querySelectorAll('#gridpanel [data-grid]').forEach(b => b.onclick = () => setMode(b.dataset.grid));
  $('gridfile').onfocus = fill;
  $('gridfile').onchange = () => { remember(); if (st.mode !== 'off') setMode(st.mode); };
  $('gridip').value = remembered().ip || '';
  $('gridip').onchange = () => { remember(); if (st.mode !== 'off') setMode(st.mode); };
  refresh();
  return { offer, place, fill };
})();
