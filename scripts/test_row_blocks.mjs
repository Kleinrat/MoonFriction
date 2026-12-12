// Run after building the JS release API. Compare against disk-csv's entire
// MoonBit stream, and check the Merkle frontier against a materialized tree.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {appendFileSync} from 'node:fs';
import {mkdtemp, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {scanCsv} from './disk-csv.mjs';
import {diffBlocks} from './row-blocks.mjs';

const dir = await mkdtemp(join(tmpdir(), 'moonfriction-blocks-'));
const before = join(dir, 'a.csv'), after = join(dir, 'b.csv');
const defaults = {memoryMiB:1, onHeader() {}, onChange() {}};
const diff = options => diffBlocks(before, after, {...defaults, ...options});
const files = (a, b) => Promise.all([writeFile(before, a), writeFile(after, b)]);
let checked = 0;

async function full(file) {
  let header;
  const data = [];
  const result = await scanCsv(file, {
    memoryMiB:1, onHeader(cells) { header = cells; },
    onRow(cells, lo, hi) { data.push({cells, lo, hi}); },
  });
  return {header, data, ...result};
}

async function check(a, b) {
  await files(a, b);
  const old = await full(before), next = await full(after);
  assert.deepEqual(old.header, next.header);
  const expected = [], changes = [], headers = [];
  for (let i = 0; i < Math.max(old.rows, next.rows); i++) {
    const p = old.data[i] ?? null, q = next.data[i] ?? null;
    if (JSON.stringify(p) !== JSON.stringify(q)) expected.push([i + 1, p, q]);
  }
  const result = await diff({
    oldRows:old.rows,
    onHeader(names) { headers.push(names); },
    onChange(...change) { changes.push(change); },
  });
  assert.equal(result.fallback, null);
  assert.deepEqual(headers, [old.header]);
  assert.deepEqual(changes, expected);
  assert.equal(result.changed_rows, expected.length);
  assert.equal(result.old_rows, old.rows);
  assert.equal(result.new_rows, next.rows);
  assert.equal(result.before_sha256, old.sha256);
  assert.equal(result.after_sha256, next.sha256);
  assert.equal(result.skipped_blocks + result.parsed_blocks, Math.ceil(Math.max(old.rows, next.rows) / 256));
  assert.equal(result.old_root === result.new_root, old.sha256 === next.sha256);
  checked++;
  return result;
}

function merkle(header, rows) {
  const hash = bytes => createHash('sha256').update(bytes).digest();
  const leaves = [header];
  for (let i = 0; i < rows.length; i += 256) leaves.push(rows.slice(i, i + 256).join(''));
  let layer = leaves.map(s => hash(Buffer.from('\0' + s)));
  while (layer.length > 1) {
    const parents = [];
    for (let i = 0; i < layer.length; i += 2)
      parents.push(layer[i + 1] ? hash(Buffer.concat([Buffer.of(1),layer[i],layer[i+1]])) : layer[i]);
    layer = parents;
  }
  return layer[0].toString('hex');
}

try {
  await check('id', 'id\r\n');
  await check('id\n', 'id\r\n\r\n');
  await check('id\rvalue', 'id');
  await check('id\nvalue', 'id\nvalue\nmore');
  await check('id\n"1"\n', '\ufeffid\r1\r');
  await check('id\n"ok"', 'id\n"\r\n\r\n"');
  await check('id\n\n\n', 'id\rx\r\r');
  await check('id\n\ufeffa', 'id\na');
  const header = '\ufeffid,"city\r\nname"\r';
  const rows = Array.from({length:3333}, (_, i) =>
    i + ',' + ['"a\rb"', '"a\n""b"', '"a,\r\nb"', '零😀', '', 'A\0B'][i % 6] + ['\r','\n','\r\n'][i % 3]);
  for (const count of [0,1,255,256,257,511,512,513,768,1025,1793,3333]) {
    const sample = rows.slice(0, count);
    const raw = header + sample.join('');
    const unchanged = await check(raw, raw);
    assert.equal(unchanged.parsed_blocks, 0);
    assert.equal(unchanged.old_root, merkle(header, sample));
    await check(raw, raw + '9,"🧡\r"');
    await check(raw + '9,"🧡\r"', raw);
  }

  const all = header + rows.join(''), changed = rows.slice();
  changed[255] = '255,"提,示"\n';
  changed[256] = '\ufeff256,"a,b"\r\n';
  changed[3300] = '3300,"xx\ryy"\r';
  const sparse = await check(all, header + changed.join(''));
  assert.equal(sparse.new_root, merkle(header, changed));
  assert.equal(sparse.parsed_blocks, 3);
  assert.deepEqual(await diff({validateBefore:true}), sparse);
  // A partial block may grow to a full one and continue into a new block.
  const tail = 'a\n'.repeat(300), prefix = 'v\n' + 'b\n'.repeat(3060);
  await check(prefix, prefix + tail);
  await check(prefix + tail, prefix);
  // Changes in location alone must be emitted even for later identical bytes.
  await check('v\n' + 'x\n'.repeat(260), 'v\n' + 'x\n'.repeat(255) + '"x\ny"\n' + 'x\n'.repeat(4));
  // A standalone CR on the header must not consume the later block's LF.
  await check('v\r' + 'x\n'.repeat(257), 'v\r' + 'x\n'.repeat(256) + '\n');

  // End the first read in the first byte of a CRLF, doubled quote or emoji.
  for (const split of ['\r\n','""','🍵']) {
    const prefix = 'v\n' + ('v'.repeat(1000) + '\n').repeat(256);
    const pad = 'p'.repeat(4 * 65536 - Buffer.byteLength(prefix));
    const raw = prefix + '"' + pad + split + 'tail"\r\n';
    await check(raw, raw.replace('tail', 'new'));
  }

  for (const bad of ['', '\ufeff', 'id,id\n', ' \n', 'id\n"unterminated', 'id\nx""\n',
    'id\n"q"x', 'id\n1,2', Buffer.from([105,100,10,0xc3,0x28]), 'id\n' + 'z'.repeat(65537),
    'id\n' + 'x\n'.repeat(256) + '"q" garbage\n']) {
    await files('id\n1\n', bad);
    await assert.rejects(full(after));
    const rejected = await diff();
    assert.ok(rejected.fallback);
    assert.equal(rejected.after_sha256, null);
  }
  // A standalone patch producer must reject bad bytes even in identical blocks.
  for (const invalid of ['id\n1,2\n', 'id\na""b\n', Buffer.from([105,100,10,0xff,10])]) {
    await files(invalid, invalid);
    assert.ok((await diff({validateBefore:true})).fallback);
  }
  await files('id\n1', 'name\n1');
  assert.equal((await diff()).fallback, 'header_changed');
  await files('v\n', 'v\n' + ('z'.repeat(1100) + '\n').repeat(256));
  assert.equal((await diff()).fallback, 'block_too_large');
  await files('v\n' + 'a\n'.repeat(3000), 'v\n' + 'b\n'.repeat(3000));
  let calls = 0;
  assert.equal((await diff({oldRows:3000, onChange() { calls++; }})).fallback, 'too_many_changes');
  assert.equal(calls, 300);
  assert.equal((await diff()).fallback, 'too_many_changes');
  await files('v\n' + 'a\n'.repeat(3000), 'v\n' + 'b\n'.repeat(300) + 'a\n'.repeat(2700));
  assert.equal((await diff({oldRows:3000})).fallback, null);
  await files('v\n1', 'v\n2');
  assert.equal((await diff({maximumChanges:0})).fallback, 'too_many_changes');
  assert.equal((await diff({oldRows:2})).fallback, 'prior_rows_mismatch');
  await assert.rejects(diff({onChange() { throw Error('sink failed'); }}), /sink failed/);
  await assert.rejects(diff({onChange() { appendFileSync(after, '\n3'); }}), /Source changed/);
  console.log('row blocks: ' + checked + ' full-scan comparisons, Merkle and fallback checks passed');
} finally {
  await rm(dir, {recursive:true, force:true});
}
