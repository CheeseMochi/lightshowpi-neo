// The CSV editor's model, without any page: levels per row and channel, painting,
// selections, copy/paste/move, undo/redo and snapping to beats. editview.js draws it;
// tests/editcore.test.js runs it in Node.
'use strict';
const EditCore = (() => {
  // Row <-> time. rowS is frames_per_row / sample_rate from the server (24.989 ms at
  // 44.1 kHz), never 25 ms.
  const rowOf = (t, rowS) => Math.max(0, Math.floor(t / rowS + 1e-9));
  const timeOf = (row, rowS) => row * rowS;

  // Snap grid times: beats, half or quarter beats; 'row' = no snapping
  function grid(beats, mode) {
    if (mode === 'row' || !beats.length) return null;
    const parts = mode === 'quarter' ? 4 : mode === 'half' ? 2 : 1;
    const out = [];
    for (let i = 0; i < beats.length; i++) {
      out.push(beats[i]);
      if (i + 1 < beats.length) for (let k = 1; k < parts; k++) out.push(beats[i] + (beats[i + 1] - beats[i]) * k / parts);
    }
    return out;
  }
  // The row nearest to time t on the grid
  function snapRow(t, rowS, points) {
    if (!points) return Math.max(0, Math.round(t / rowS));
    let lo = 0, hi = points.length - 1;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (points[mid] < t) lo = mid + 1; else hi = mid; }
    let best = points[lo];
    if (lo > 0 && Math.abs(points[lo - 1] - t) < Math.abs(best - t)) best = points[lo - 1];
    return Math.max(0, Math.round(best / rowS));
  }

  class Model {
    // values: Uint8Array rows*channels, row by row. dimmable[c]: takes levels below full.
    constructor(rows, channels, values, range, dimmable) {
      this.rows = rows; this.channels = channels; this.range = range;
      this.v = Uint8Array.from(values);
      this.dimmable = dimmable || new Array(channels).fill(false);
      this.undos = []; this.redos = []; this.step = null;
      this.version = 0;               // bumps on every change (for "unsaved" and redraws)
    }
    at(r, c) { return this.v[r * this.channels + c]; }
    // A relay channel is either off or full on
    level(c, want) { return this.dimmable[c] ? Math.max(0, Math.min(this.range, Math.round(want))) : (want > 0 ? this.range : 0); }

    // -- undo steps: every change between begin() and end() undoes together ------
    begin() { if (!this.step) this.step = new Map(); }
    set(r, c, value) {
      if (r < 0 || r >= this.rows || c < 0 || c >= this.channels) return;
      const i = r * this.channels + c;
      if (this.v[i] === value) return;
      const own = !this.step;
      if (own) this.begin();
      if (!this.step.has(i)) this.step.set(i, this.v[i]);
      this.v[i] = value;
      if (own) this.end();
    }
    end() {
      const step = this.step; this.step = null;
      if (!step || !step.size) return false;
      const idx = Int32Array.from(step.keys());
      const before = Uint8Array.from(step.values());
      const after = Uint8Array.from(idx, i => this.v[i]);
      const changed = after.some((a, k) => a !== before[k]);
      if (!changed) return false;
      this.undos.push({ idx, before, after }); this.redos = [];
      if (this.undos.length > 200) this.undos.shift();
      this.version++;
      return true;
    }
    undo() { return this._swap(this.undos, this.redos, 'before'); }
    redo() { return this._swap(this.redos, this.undos, 'after'); }
    _swap(from, to, key) {
      const s = from.pop();
      if (!s) return false;
      s.idx.forEach((i, k) => { this.v[i] = s[key][k]; });
      to.push(s); this.version++;
      return true;
    }

    // -- edits (each is one undo step) ------------------------------------------
    // Paint rows [r0, r1) of channels [c0, c1] with a level (0 = erase)
    fill(c0, c1, r0, r1, want) {
      this.begin();
      for (let c = Math.min(c0, c1); c <= Math.max(c0, c1); c++) {
        const value = this.level(c, want);
        for (let r = Math.max(0, r0); r < Math.min(this.rows, r1); r++) this.set(r, c, value);
      }
      return this.end();
    }
    copy(sel) {
      const rows = sel.r1 - sel.r0, chans = sel.c1 - sel.c0 + 1, data = new Uint8Array(rows * chans);
      for (let r = 0; r < rows; r++) for (let k = 0; k < chans; k++) data[r * chans + k] = this.at(sel.r0 + r, sel.c0 + k);
      return { rows, chans, data };
    }
    // Paste with the clip's top-left at (row, channel); off the end is dropped
    paste(clip, row, chan) {
      this.begin();
      this._paste(clip, row, chan);
      return this.end();
    }
    _paste(clip, row, chan) {
      for (let r = 0; r < clip.rows; r++) for (let k = 0; k < clip.chans; k++) {
        const c = chan + k;
        if (c < this.channels) this.set(row + r, c, this.level(c, clip.data[r * clip.chans + k]));
      }
    }
    clear(sel) { return this.fill(sel.c0, sel.c1, sel.r0, sel.r1, 0); }
    // Move a selection by dRows and dChans; returns the moved selection
    move(sel, dRows, dChans) {
      const clip = this.copy(sel);
      const r0 = Math.max(0, Math.min(this.rows - clip.rows, sel.r0 + dRows));
      const c0 = Math.max(0, Math.min(this.channels - clip.chans, sel.c0 + dChans));
      this.begin();
      for (let r = sel.r0; r < sel.r1; r++) for (let c = sel.c0; c <= sel.c1; c++) this.set(r, c, 0);
      this._paste(clip, r0, c0);
      this.end();
      return { r0, r1: r0 + clip.rows, c0, c1: c0 + clip.chans - 1 };
    }
    // Replace everything (e.g. after the server's relay fix) as one undo step
    replace(values) {
      this.begin();
      for (let i = 0; i < values.length; i++) this.set(Math.floor(i / this.channels), i % this.channels, values[i]);
      return this.end();
    }
    // Runs of equal value in rows [from, to) of channel c: [[start, end, value], ...]
    runs(c, from, to) {
      const out = [];
      from = Math.max(0, from); to = Math.min(this.rows, to);
      let start = from, cur = from < to ? this.at(from, c) : 0;
      for (let r = from + 1; r <= to; r++) {
        const v = r < to ? this.at(r, c) : -1;
        if (v !== cur) { if (cur > 0) out.push([start, r, cur]); start = r; cur = v; }
      }
      return out;
    }
  }

  // base64 <-> bytes, in the browser (btoa/atob) or Node (Buffer)
  function toBase64(bytes) {
    if (typeof Buffer !== 'undefined') return Buffer.from(bytes).toString('base64');
    let s = '';
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }
  function fromBase64(text) {
    if (typeof Buffer !== 'undefined') return Uint8Array.from(Buffer.from(text, 'base64'));
    const s = atob(text), out = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  }

  return { Model, rowOf, timeOf, grid, snapRow, toBase64, fromBase64 };
})();
if (typeof module !== 'undefined') module.exports = EditCore;
