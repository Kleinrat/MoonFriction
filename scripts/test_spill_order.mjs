import assert from 'node:assert/strict';
import {mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {basename, join} from 'node:path';
import {sort_disk_block} from '../_build/js/release/build/src/api/api.js';
import {reader, SpillStore} from './spill.mjs';

const unicode = [
  'z', 'é', 'e\u0301', 'e', '\uE000', '😀', '😀a', 'a', 'aa', 'a',
  'a\u0000', 'a\t', 'A', '中', '\uFFFF', '𐀀',
];
const chunk = 64 * 1024;
// The first emoji straddles a reader chunk boundary when written alone.
const boundary = 'x'.repeat(chunk - 1);
const records = [...unicode, boundary, boundary + '😀', boundary + '\uE000',
  boundary + '😀', 'x'.repeat(chunk + 1)];

// Array.sort() is an independent UTF-16 lexical ordering oracle.
const ends = [];
let end = 0;
for (const record of records) ends.push(end += record.length);
const packed = [];
assert.equal(sort_disk_block(records.join(''), ends.length, i => ends[i], s => packed.push(s)), '');
assert.deepEqual(packed, [...records].sort());

for (const [block, count, ends] of [
  ['🌊', 2, [1, 2]], ['A🌊B', 3, [1, 2, 4]],
  ['abc', -1, []], ['abc', 4, []], ['abc', 0, []],
  ['abc', 2, [0, 3]], ['abc', 2, [1, 1]],
  ['abc', 2, [2, 1]], ['abc', 2, [1, 4]], ['abc', 2, [1, 2]],
]) {
  const output = [];
  assert.notEqual(sort_disk_block(block, count, i => ends[i], s => output.push(s)), '');
  assert.deepEqual(output, []);
}

const root = mkdtempSync(join(tmpdir(), 'moonfriction-spill-order-'));
function withStore(budget, test) {
  const store = new SpillStore(root, budget);
  try { test(store); } finally { store.close(); }
  assert.deepEqual(readdirSync(root), []);
}
function readAll(run, maxLine) {
  const input = reader(run, maxLine);
  try {
    const records = [];
    for (let line; (line = input.next()) !== ''; ) records.push(line);
    assert.equal(input.next(), '');
    return records;
  } finally { input.close(); }
}

try {
  const budget = 160 * 1024;
  const multi = Array.from({length: 11}, (_, i) =>
    [unicode[i], boundary + String(10 - i).padStart(2, '0'), unicode[15 - i]]).flat();
  multi.push(...records);

  // A nested writer must survive the runs and intermediate merges created by
  // finish; the final bytes must contain all records, including duplicates.
  for (const framing of [false, true]) withStore(budget, store => {
    for (const line of multi) store.add(line);
    const sorted = store.create(write => {
      if (framing) write('prefix');
      store.finish(write);
      if (framing) write('suffix');
    });
    const expected = [...multi].sort();
    if (framing) {
      expected.unshift('prefix');
      expected.push('suffix');
    }
    assert.ok(store.stats.runs > 1);
    assert.ok(store.stats.merges > 0);
    assert.deepEqual(readAll(sorted, budget), expected);
    assert.equal(sorted.size, Buffer.byteLength(expected.join('\n') + '\n'));
    assert.deepEqual(readdirSync(store.dir), [basename(sorted.path)]);
  });

  withStore(budget, store => {
    // Exact and above-64-KiB lines; inspect both decoder and output boundaries.
    for (const line of [boundary, boundary + 'x', boundary + '😀', '中'.repeat(24000)]) {
      const run = store.create(write => { write(line); write('tail'); });
      assert.deepEqual(readAll(run, line.length), [line, 'tail']);
      assert.throws(() => readAll(run, line.length - 1), /oversized|damaged/i);
    }
    const small = store.create(write => write('small'));
    assert.throws(() => readAll(small, 4), /oversized|damaged/i);

    // Same-length corruption must fail verification even with intact line endings.
    const damaged = store.create(write => { write('abc'); write('xyz'); });
    const bytes = readFileSync(damaged.path);
    bytes[0] = 100;
    writeFileSync(damaged.path, bytes);
    assert.throws(() => readAll(damaged, budget), /damaged/i);
  });

  withStore(128, store => {
    store.add('kept');
    assert.throws(() => store.add('x'.repeat(33)), /sort buffer/i);
    assert.deepEqual(readdirSync(store.dir), []);
    const output = [];
    store.finish(line => output.push(line));
    assert.deepEqual(output, ['kept']);
  });
  console.log('Spill sorting: UTF-16 order, invalid partitions, nested merges, I/O boundaries and integrity passed');
} finally { rmSync(root, {recursive:true, force:true}); }
