// CLI JSON must agree with the materialized MoonBit API, including error priority.
// scripts/test_reconcile.py separately checks the semantics against CSV + SQLite.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {open_lookup_csv, reconcile_csv_options} from '../_build/js/release/build/src/api/api.js';

const cli = path.join(import.meta.dirname, 'cli.mjs');
const native = path.join(import.meta.dirname, '../_build/native/release/build/examples/native-lookup/native-lookup.exe');
const dir = mkdtempSync(path.join(tmpdir(), 'moonfriction-lookup-'));
const files = ['主表.csv', '明细.csv'].map(name => path.join(dir, name));
const pair = [['id', 'ref']];
let cases = 0;

function check(name, master, detail, {keys = pair, trim = false, limit, status = 1} = {}) {
  const tables = [master, detail].map((text, i) => {
    writeFileSync(files[i], text);
    return open_lookup_csv(path.basename(files[i]), text);
  });
  const columns = [0, 1].map(i => JSON.stringify(keys.map(k => k[i])));
  const expected = JSON.parse(reconcile_csv_options(...tables, ...columns, limit ?? 5, trim, false));
  assert.equal(expected.complete ? (expected.ok ? 0 : 1) : 2, status, name + ' fixture');
  const args = [cli, 'reconcile', ...files, ...keys.flatMap(k => ['--key', ...k])];
  if (trim) args.push('--trim-keys');
  if (limit !== undefined) args.push('--max-examples', String(limit));
  const run = spawnSync(process.execPath, args, {encoding: 'utf8', maxBuffer: 8 * 1024 * 1024});
  if (run.error) throw run.error;
  assert.equal(run.status, status, name + ': ' + run.stderr);
  assert.equal(run.stderr, '', name);
  const actual = JSON.parse(run.stdout);
  if (process.argv.includes('--native')) {
    const nativeRun = spawnSync(native, args.slice(1), {encoding: 'utf8', maxBuffer: 8 * 1024 * 1024});
    if (nativeRun.error) throw nativeRun.error;
    assert.equal(nativeRun.status, status, name + ': ' + nativeRun.stderr);
    assert.equal(nativeRun.stderr, '', name);
    assert.equal(nativeRun.stdout, run.stdout, name);
  }
  assert.deepEqual(actual, expected, name);
  if (status === 2) assert.equal('report' in actual, false, name);
  cases++;
  return actual.report;
}

function csv(header, rows) {
  const quoted = value => '"' + value.replaceAll('"', '""') + '"';
  return '\uFEFF' + header + '\r\n' + rows.map((row, i) =>
    row.map(quoted).join(',') + ['\n', '\r', '\r\n'][i % 3]).join('');
}

function generated() {
  let seed = 421;
  const values = ['', 'x', 'X', '001', '1', ' x ', '\t', '\u0085', '\u3000中\u00a0',
    '\uFEFFx', 'a|b', 'a,b', 'a"b', '😀', 'a\r\nb', '\n', 'a\rb', 'é', 'e\u0301'];
  function pick() {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return values[seed % values.length];
  }
  const rows = n => Array.from({length: n}, () => [pick(), pick(), pick()]);
  const master = csv('zone,note,id', rows(320));
  const detail = csv('ref,site,extra', rows(510));
  const keys = [['id', 'ref'], ['zone', 'site']];
  check('generated default limit', master, detail, {keys});
  for (const trim of [false, true]) {
    for (const limit of [0, 1, 10000]) {
      const report = check('generated trim=' + trim + ' limit=' + limit, master, detail, {keys, trim, limit});
      for (const group of Object.values(report).filter(v => typeof v === 'object')) {
        assert.ok(group.count > 0);
        assert.equal(group.examples.length, Math.min(limit, group.count));
      }
    }
  }
}

function boundaries() {
  // Straddle consecutive 64 KiB boundaries with a UTF-8 sequence, "" and CRLF.
  let detail = '\uFEFFref,note\r\nA,"';
  for (const [i, token] of ['😀', '""', '\r\n'].entries()) {
    detail += 'x'.repeat((i + 1) * 65536 - 1 - Buffer.byteLength(detail)) + token;
  }
  detail += 'end"\rB,one\nB,two\r\nX,last';
  const master = 'id\nB\nB\nA';
  const report = check('chunk boundaries', master, detail);
  assert.deepEqual(report.ambiguous_reference.examples.map(e => e.lines), [[4, 4], [5, 5]]);
  const prefix = '\uFEFFid,note\r\nA,';
  const wideMaster = prefix + 'x'.repeat(65535 - Buffer.byteLength(prefix)) + '\r\nB,b\nB,c';
  const multi = check('master CRLF boundary', wideMaster, 'ref\nA\nB');
  assert.deepEqual(multi.ambiguous_reference.examples[0].master_lines, [[3, 3], [4, 4]]);
  check('late syntax error after multiple chunks', master, detail + '\nX,"unfinished', {status: 2});
}

try {
  check('header only', '\uFEFFid\r\n', 'ref', {status: 0});
  check('clean with unused keys', 'id\n001\nA\nB', 'ref\r001\r\nA', {status: 0});
  check('single-column blank rows', 'id\nA\n\n""', 'ref\n\nA\n\n""');
  const master = '\uFEFFid,label\r\n" A ","a\r\nb"\rA,b\nA,c\r\n,empty\rU,z\nU,y';
  const detail = 'ref,note\n"\u3000A\u00a0","line\rbreak"\r\n\t,empty\r"😀""\n末",missing';
  const report = check('raw keys and physical spans', master, detail, {trim: true});
  assert.deepEqual(report.ambiguous_reference.examples, [
    {key: ['\u3000A\u00a0'], lines: [2, 3], master_lines: [[2, 3], [4, 4]]},
  ]);
  assert.deepEqual(report.unused_master_keys.examples, [{key: ['U'], lines: [7, 7], master_lines: []}]);

  // Distinct tuples that would collide if simply concatenated or delimiter-joined.
  const tuples = [['ab', 'c'], ['a', 'bc'], ['__proto__', 'constructor'], ['Aa', 'BB'], ['BB', 'Aa']];
  for (const sep of ['|', ',', '\0', '\x1f', ':', '","', '\n']) {
    tuples.push(['a' + sep + 'b', 'c'], ['a', 'b' + sep + 'c']);
  }
  check('tuple boundaries', csv('a,b', tuples), csv('y,x', tuples.map(([a,b]) => [b,a])),
    {keys: [['b','y'], ['a','x']], status: 0});
  generated();
  boundaries();

  const ok = 'id\nA';
  for (const [name, left, right, keys] of [
    ['missing master header', '', 'ref\nA'],
    ['signature only', ok, '\uFEFF'],
    ['only one BOM is consumed', ok, '\uFEFF\uFEFFref\nA'],
    ['blank header cell', 'id, \nA,B', 'ref\nA'],
    ['duplicate header', ok, 'ref,ref\nA,B'],
    ['short master row', 'id,label\nA,"a\nb"\rB', 'ref\nA'],
    ['long detail row', ok, 'ref\n"A\r\nB"\rA,B'],
    ['unknown column', ok, 'REF\nA'],
    ['repeated key', 'id,n\nA,B', 'ref,x\nA,B', [['id','ref'], ['n','ref']]],
    ['bad closing quote', 'id\nA\nA\n"closed"x', 'ref\nA'],
    ['unquoted quote', ok, 'ref\nA\nX\nbad"quote'],
    ['syntax before width', ok, 'ref\nA,B\n"unfinished'],
    ['detail shape before master key', 'wrong\nA', 'ref\nA,B'],
    ['master before detail', 'id,id\nA,B', 'ref\n"unfinished'],
  ]) check(name, left, right, {keys, status: 2});
  console.log('Lookup CLI JSON and exit codes match the batch API in ' + cases + ' cases.');
} finally {
  rmSync(dir, {recursive: true, force: true});
}
