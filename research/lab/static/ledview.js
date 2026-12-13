// The LED panel on the Compare tab: draws what /api/led/render says the show's
// LEDs do, in time with the preview's own player. Uses $, S, api, toast and esc
// from index.html.
'use strict';
const LedView = (() => {
  const GAP = '(blank)';            // typed to empty a setting
  const FACTS = ['leds'];           // what the device has, not a setting to try
  const STRIP_ROW = 100;            // LEDs per line when a long strip is wrapped
  // LEDs dim linearly, screens don't: half power on an LED looks like 188, not 128
  const GAMMA = Uint8Array.from({ length: 256 }, (_, v) => Math.round(255 * Math.pow(v / 255, 1 / 2.2)));

  let info = null;                  // /api/led
  let mine = {};                    // {file: {key: value}}: settings to try
  let chosen = [];                  // LED files drawn, in led_config order
  let views = [];                   // what is on screen: {led, canvas, last}
  let shownKey = '', wantedKey = '', timer = null;
  let loads = 0;                    // Load re-reads the files, so it must redraw too

  // ---- what the lab remembers, per config folder (in this browser) ----------
  const storeKey = () => 'lab-led:' + info.config_dir;
  function save() { localStorage.setItem(storeKey(), JSON.stringify({ mine, chosen })); }
  function restore() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(storeKey())) || {}; } catch (e) { /* start fresh */ }
    const known = (f) => f in info.files;
    mine = Object.fromEntries(Object.entries(saved.mine || {}).filter(([f]) => known(f)));
    chosen = (saved.chosen || info.active).filter(known);
  }

  // The tried settings with (facts) or without (tries) what is simply true of the device
  const pick = (keep) => Object.fromEntries(Object.entries(mine)
    .map(([f, o]) => [f, Object.fromEntries(Object.entries(o).filter(([k]) => keep(k)))])
    .filter(([, o]) => Object.keys(o).length));
  const facts = () => pick(k => FACTS.includes(k));
  const tries = () => pick(k => !FACTS.includes(k));

  // ---- config folder, files and the settings form ---------------------------
  function setInfo(data) {
    info = data; loads++;
    $('leddir').value = info.config_dir;
    $('leddirs').innerHTML = info.config_dirs.map(d => `<option value="${esc(d)}">`).join('');
    restore(); renderFiles(); renderForms();
    if (typeof GridLink !== 'undefined') GridLink.fill();   // loads after this file
  }
  function renderFiles() {
    const names = Object.keys(info.files).sort((a, b) =>
      (info.files[a].template - info.files[b].template) || a.localeCompare(b));
    $('ledfiles').innerHTML = 'LED configs ' + names.map(n =>
      `<label class="chk"><input type="checkbox" data-led="${esc(n)}" ${chosen.includes(n) ? 'checked' : ''}> ${esc(n)}
       ${info.active.includes(n) ? '<span class="tag">in the show</span>' : info.files[n].template ? '<span class="tag">template</span>' : ''}</label>`).join('');
    $('ledfiles').querySelectorAll('[data-led]').forEach(el => el.onchange = () => {
      const n = el.dataset.led;
      chosen = el.checked ? [...chosen, n] : chosen.filter(x => x !== n);
      // The show's order decides which columns an EXTEND config gets
      const at = (x) => info.active.includes(x) ? info.active.indexOf(x) : info.active.length;
      chosen.sort((a, b) => at(a) - at(b));
      save(); renderForms();
    });
  }
  const value = (file, key) => (mine[file] && key in mine[file]) ? mine[file][key] : info.files[file].values[key];
  function applies(file, when) {
    const matrix = value(file, 'led_configuration').toUpperCase() === 'MATRIX';
    if (when === 'all') return true;
    if (when === 'matrix') return matrix;
    if (when === 'nanoleaf') return info.files[file].connection === 'NANOLEAF';
    if (when === 'group') return !matrix && value(file, 'pattern_type').toUpperCase() === 'GROUP';
    return !matrix;
  }
  function field(file, s) {
    const now = info.files[file].values[s.key], set = mine[file] && s.key in mine[file];
    const val = set ? (mine[file][s.key] === '' ? GAP : mine[file][s.key]) : '';
    const attrs = `data-file="${esc(file)}" data-key="${s.key}"`;
    if (s.type === 'choice') {
      return `<label class="chk" title="${esc(s.hint)}">${s.key} <select ${attrs}><option value="">(${esc(now || 'default')})</option>` +
        s.choices.map(c => `<option ${c === val ? 'selected' : ''}>${esc(c)}</option>`).join('') + '</select></label>';
    }
    const size = s.type === 'text' ? 22 : 8;
    return `<label class="chk" title="${esc(s.hint)}">${s.key} <input ${attrs} size="${size}" value="${esc(val)}" placeholder="${esc(now || s.hint || 'blank')}"></label>`;
  }
  function renderForms() {
    const open = new Set([...$('ledforms').querySelectorAll('details[open]')].map(d => d.dataset.form));
    $('ledforms').innerHTML = chosen.map(f => `<details data-form="${esc(f)}" ${open.has(f) ? 'open' : ''}>
      <summary>${esc(f)} <span class="tag" data-count="${esc(f)}"></span></summary>
      <div class="grid">${info.schema.filter(s => applies(f, s.when)).map(s => field(f, s)).join('')}</div></details>`).join('')
      || '<span class="muted">Tick an LED config above. The templates let you try lights you don\'t have yet.</span>';
    $('ledforms').querySelectorAll('[data-key]').forEach(el => el.onchange = () => {
      const { file, key } = el.dataset, v = el.value.trim();
      mine[file] = mine[file] || {};
      if (v === '') delete mine[file][key]; else mine[file][key] = v === GAP ? '' : v;
      if (!Object.keys(mine[file]).length) delete mine[file];
      save();
      // Only these decide which fields show; a rebuild would drop the cursor
      if (key === 'led_configuration' || key === 'pattern_type') renderForms(); else renderSnippet();
    });
    renderSnippet();
  }
  function renderSnippet() {
    const section = Object.fromEntries(info.schema.map(s => [s.key, s.section]));
    const changed = tries();
    $('ledforms').querySelectorAll('[data-count]').forEach(el => {
      const n = Object.keys(changed[el.dataset.count] || {}).length;
      el.textContent = `${n} changed`; el.style.display = n ? '' : 'none';
    });
    const text = chosen.filter(f => changed[f]).map(f => {
      const by = {};
      Object.entries(changed[f]).forEach(([k, v]) => (by[section[k]] = by[section[k]] || []).push(`${k} = ${v}`));
      return `# ${f}\n` + Object.entries(by).map(([s, lines]) => `[${s}]\n${lines.join('\n')}`).join('\n');
    }).join('\n\n');
    $('ledsnippet').textContent = text;
    $('ledsnippetbox').style.display = text ? 'block' : 'none';
  }

  // ---- the preview's player (same origin, so its page can be read) -----------
  function player() {
    const d = $('preview').contentDocument, audio = d && d.getElementById('a');
    const song = $('bundlesel').value, bundle = S && S.bundles[song];
    if (!audio || !bundle) return null;
    const index = [...d.querySelectorAll('#variants button')].findIndex(b => b.classList.contains('sel'));
    const variant = bundle.variants[index];
    if (!variant) return null;
    const part = d.getElementById('m-full').classList.contains('sel') ? 'full' : 'clip';
    return { song, built: bundle.built_at, variant: variant.name, part,
             t: audio.currentTime + (part === 'clip' ? bundle.clip_start_s || 0 : 0) };
  }

  // ---- fetching frames --------------------------------------------------------
  async function fetchFrames(p, overrides) {
    const r = await fetch('/api/led/render', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ song: p.song, variant: p.variant, part: p.part, files: chosen, overrides }) });
    if (!r.ok) {
      const d = (await r.json().catch(() => ({}))).detail;
      throw new Error(typeof d === 'string' ? d : JSON.stringify(d || r.status));
    }
    return decode(await r.arrayBuffer());
  }
  // A /api/led/render (or /api/matrix/<song>/preview) reply: see server.pack_renders
  function decode(buf) {
    const n = new DataView(buf).getUint32(0, true);
    const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
    let at = 4 + n;
    head.leds.forEach(led => {
      led.times = new Float32Array(buf.slice(at, at + 4 * led.frames)); at += 4 * led.frames;
      const size = led.frames * led.width * led.height * 3;
      led.rgb = new Uint8Array(buf, at, size); at += size;
    });
    return head;
  }
  async function load(p, key) {
    $('ledstate').textContent = 'drawing…';
    try {
      const both = $('ledboth').checked && chosen.some(f => tries()[f]);
      const sets = [['', await fetchFrames(p, mine)]];
      if (both) sets.push([" · the show's settings", await fetchFrames(p, facts())]);
      if (key !== wantedKey) return;                // something changed meanwhile
      $('ledwarn').innerHTML = sets.flatMap(([label, s]) => s.warnings.map(w => `<div>${esc(w + label)}</div>`)).join('');
      showViews(sets);
      $('ledstate').textContent = '';
    } catch (e) {
      if (key !== wantedKey) return;
      showViews([]); $('ledwarn').textContent = e.message; $('ledstate').textContent = '';
    }
    shownKey = key;
  }

  // ---- drawing ------------------------------------------------------------------
  function showViews(sets) {
    $('ledviews').innerHTML = ''; views = [];
    sets.forEach(([label, set], si) => set.leds.forEach(led => {
      const title = document.createElement('h3');
      title.textContent = `${led.name} · ${led.kind === 'matrix' ? `${led.width} x ${led.height}` : `${led.width} LEDs`}${label}`;
      const canvas = document.createElement('canvas');
      const cols = led.kind === 'matrix' ? led.width : Math.min(led.width, STRIP_ROW);
      const rows = led.kind === 'matrix' ? led.height : Math.ceil(led.width / STRIP_ROW);
      const cell = Math.max(3, Math.min(20, Math.floor(($('ledviews').clientWidth || 900) / cols)));
      canvas.width = cols * cell; canvas.height = rows * cell;
      canvas.style.maxWidth = '100%';
      $('ledviews').append(title, canvas);
      // Only the first set (the settings being tried) goes to the real grid
      views.push({ led, ctx: canvas.getContext('2d'), cols, cell, last: -2, mirror: si === 0 });
    }));
  }
  function frameAt(times, t) {                // last frame sent by time t, or -1
    let lo = 0, hi = times.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (times[mid] <= t) lo = mid + 1; else hi = mid; }
    return lo - 1;
  }
  function draw(v, t) {
    const i = frameAt(v.led.times, t + 1e-4);
    if (i === v.last) return;
    v.last = i;
    paint(v.ctx, v.led, i, v.cols, v.cell);
    if (v.mirror && v.led.kind === 'matrix') GridLink.offer(v.led.name, v.led, i);
  }
  // Frame i of an LED (-1 = nothing sent yet) as round lights, cols across
  function paint(ctx, led, i, cols, cell) {
    const n = led.width * led.height, from = i * n * 3, rgb = led.rgb;
    ctx.fillStyle = '#05070d'; ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
    for (let p = 0; p < n; p++) {
      const k = from + p * 3;
      const lit = i >= 0 && (rgb[k] | rgb[k + 1] | rgb[k + 2]);
      ctx.fillStyle = lit ? `rgb(${GAMMA[rgb[k]]},${GAMMA[rgb[k + 1]]},${GAMMA[rgb[k + 2]]})` : '#141a29';
      ctx.beginPath();
      ctx.arc((p % cols + .5) * cell, (Math.floor(p / cols) + .5) * cell, cell * .4, 0, 7);
      ctx.fill();
    }
  }
  function tick() {
    requestAnimationFrame(tick);
    if (!info || !$('ledon').checked || !$('tab-compare').classList.contains('on')) return;
    const p = player();
    if (!p) return;
    const key = JSON.stringify([loads, info.config_dir, p.song, p.built, p.variant, p.part, chosen, mine, $('ledboth').checked]);
    if (key !== wantedKey) {
      wantedKey = key; clearTimeout(timer);
      if (chosen.length) timer = setTimeout(() => load(p, key), 150);
      else { showViews([]); $('ledwarn').textContent = ''; $('ledstate').textContent = ''; shownKey = key; }
    }
    if (shownKey === wantedKey) views.forEach(v => draw(v, p.t));
  }

  $('leddirload').onclick = async () => {
    try { setInfo(await api('POST', '/api/led/config-dir', { path: $('leddir').value })); }
    catch (e) { toast(e.message, true); }
  };
  $('ledon').onchange = () => { $('ledbody').style.display = $('ledon').checked ? '' : 'none'; };
  $('ledreset').onclick = () => { mine = facts(); save(); renderForms(); };
  $('ledcopy').onclick = () => navigator.clipboard.writeText($('ledsnippet').textContent)
    .then(() => toast('Copied'), () => toast('Select the text and copy it', true));

  api('GET', '/api/led').then(setInfo).catch(e => { $('ledwarn').textContent = e.message; });
  requestAnimationFrame(tick);
  // The settings being tried for one LED file (Compare tab), for other tabs' previews
  const tried = (file) => Object.assign({}, (mine && mine[file]) || {});
  // LED configs the real-grid panel can drive: MATRIX over sACN
  const grids = () => !info ? [] : Object.keys(info.files).filter(f =>
    info.files[f].connection === 'SACN' && value(f, 'led_configuration').toUpperCase() === 'MATRIX').sort();
  return { frameAt, decode, paint, tried, grids };
})();
