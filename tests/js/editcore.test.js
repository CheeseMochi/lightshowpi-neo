// Node tests for research/lab/static/editcore.js (run by tests/test_research_editcore.py)
'use strict';
const assert = require('assert');
const path = require('path');
const E = require(path.join(__dirname, '..', '..', 'research', 'lab', 'static', 'editcore.js'));

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

const ROW_S = 1102 / 44100;
const model = () => new E.Model(100, 3, new Uint8Array(300), 255, [false, false, true]);

test('rows and times use the real row length', () => {
  assert.strictEqual(E.rowOf(10, ROW_S), 400);           // 10 s = row 400.18 -> 400
  assert.ok(Math.abs(E.timeOf(400, ROW_S) - 9.9955) < 1e-3);
  assert.strictEqual(E.rowOf(-1, ROW_S), 0);
});

test('snapping to beats, half and quarter beats', () => {
  const beats = [1, 2, 3];
  assert.strictEqual(E.snapRow(1.4, 0.1, E.grid(beats, 'beat')), 10);
  assert.strictEqual(E.snapRow(1.4, 0.1, E.grid(beats, 'half')), 15);
  assert.strictEqual(E.snapRow(1.3, 0.1, E.grid(beats, 'quarter')), 13);   // 1.25 -> row 12.5 rounds to 13
  assert.strictEqual(E.snapRow(1.44, 0.1, E.grid(beats, 'row')), 14);
  assert.strictEqual(E.snapRow(9, 0.1, E.grid(beats, 'beat')), 30);
});

test('relay channels are on or off, dimmable ones keep a level', () => {
  const m = model();
  m.fill(0, 2, 10, 20, 100);
  assert.strictEqual(m.at(10, 0), 255);
  assert.strictEqual(m.at(19, 2), 100);
  assert.strictEqual(m.at(20, 0), 0);
});

test('a fill is one undo step, and redo brings it back', () => {
  const m = model();
  m.fill(0, 1, 0, 50, 255);
  m.fill(2, 2, 5, 6, 30);
  assert.strictEqual(m.undos.length, 2);
  m.undo();
  assert.strictEqual(m.at(5, 2), 0);
  assert.strictEqual(m.at(0, 0), 255);
  m.undo();
  assert.strictEqual(m.at(0, 0), 0);
  assert.ok(!m.undo());
  m.redo(); m.redo();
  assert.strictEqual(m.at(5, 2), 30);
  m.fill(1, 1, 90, 95, 255);
  assert.strictEqual(m.redos.length, 0);                    // a new edit clears redo
});

test('no-op edits leave no undo step and no version bump', () => {
  const m = model();
  const v = m.version;
  assert.ok(!m.fill(0, 0, 0, 10, 0));
  assert.strictEqual(m.undos.length, 0);
  assert.strictEqual(m.version, v);
});

test('copy and paste, cut off at the end of the song and the last channel', () => {
  const m = model();
  m.fill(0, 0, 0, 4, 255);
  m.fill(2, 2, 2, 3, 77);
  const clip = m.copy({ r0: 0, r1: 4, c0: 0, c1: 2 });
  assert.deepStrictEqual([clip.rows, clip.chans], [4, 3]);
  m.paste(clip, 98, 1);
  assert.strictEqual(m.at(98, 1), 255);                     // channel 0 -> 1
  assert.strictEqual(m.at(99, 1), 255);
  assert.strictEqual(m.at(98, 2), 0);                       // channel 1 (empty) -> 2
});

test('pasting a level into a relay channel makes it full on', () => {
  const m = model();
  m.fill(2, 2, 0, 2, 60);
  m.paste(m.copy({ r0: 0, r1: 2, c0: 2, c1: 2 }), 10, 0);
  assert.strictEqual(m.at(10, 0), 255);
});

test('move is one undo step and stays inside the song', () => {
  const m = model();
  m.fill(0, 0, 10, 20, 255);
  const sel = m.move({ r0: 10, r1: 20, c0: 0, c1: 0 }, 85, 1);
  assert.deepStrictEqual(sel, { r0: 90, r1: 100, c0: 1, c1: 1 });
  assert.strictEqual(m.at(10, 0), 0);
  assert.strictEqual(m.at(95, 1), 255);
  assert.strictEqual(m.undos.length, 2);
  m.undo();
  assert.strictEqual(m.at(10, 0), 255);
  assert.strictEqual(m.at(95, 1), 0);
});

test('overlapping move keeps the moved cells', () => {
  const m = model();
  m.fill(0, 0, 10, 20, 255);
  m.move({ r0: 10, r1: 20, c0: 0, c1: 0 }, 5, 0);
  assert.strictEqual(m.at(12, 0), 0);
  assert.strictEqual(m.at(15, 0), 255);
  assert.strictEqual(m.at(24, 0), 255);
});

test('replace (the relay fix) is one undo step', () => {
  const m = model();
  const fixed = new Uint8Array(300); fixed[0] = 255; fixed[3] = 255;
  m.replace(fixed);
  assert.strictEqual(m.at(1, 0), 255);
  m.undo();
  assert.strictEqual(m.at(1, 0), 0);
});

test('runs for drawing', () => {
  const m = model();
  m.fill(2, 2, 3, 6, 50);
  m.fill(2, 2, 6, 8, 90);
  assert.deepStrictEqual(m.runs(2, 0, 100), [[3, 6, 50], [6, 8, 90]]);
  assert.deepStrictEqual(m.runs(2, 4, 7), [[4, 6, 50], [6, 7, 90]]);
});

test('base64 round trip', () => {
  const bytes = Uint8Array.from({ length: 70000 }, (_, i) => i % 256);
  assert.deepStrictEqual(E.fromBase64(E.toBase64(bytes)), bytes);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log('ok', name); } catch (e) { failed++; console.log('FAIL', name, '\n', e.stack); }
}
console.log(`${tests.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
