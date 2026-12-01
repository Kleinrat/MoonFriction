// Run after sh scripts/build.sh. The sink counts the output and discards each chunk.
import assert from 'node:assert/strict';
import { Buffer, constants } from 'node:buffer';
import { performance } from 'node:perf_hooks';
import {
  open_lookup_csv,
  write_reconcile_csv_sarif,
} from '../_build/js/release/build/src/api/api.js';

const detailRows = 1_000_000;
const masterCsv = 'id\nx\nx';
const detailCsv = 'id\n' + 'x\n'.repeat(detailRows);

// Only result objects contain this key in the fixture. Keep its possible prefix
// between callbacks so the count does not depend on the writer's chunk boundaries.
const marker = '"ruleId"';
let tail = '';
let results = 0;
let chunks = 0;
let maxChunkBytes = 0;
let outputBytes = 0;
let outputCodeUnits = 0;

function countChunk(chunk) {
  const size = Buffer.byteLength(chunk, 'utf8');
  outputBytes += size;
  outputCodeUnits += chunk.length;
  maxChunkBytes = Math.max(maxChunkBytes, size);
  chunks += 1;

  const window = tail + chunk;
  let position = window.indexOf(marker);
  while (position !== -1) {
    results += 1;
    position = window.indexOf(marker, position + marker.length);
  }
  tail = window.slice(-(marker.length - 1));
}

const started = performance.now();
const master = open_lookup_csv('m', masterCsv);
const detail = open_lookup_csv('d', detailCsv);
const verdict = JSON.parse(write_reconcile_csv_sarif(
  master, detail, '["id"]', '["id"]', false, 'm.csv', 'd.csv', countChunk,
));
const elapsedMs = Math.round(performance.now() - started);

assert.deepEqual(verdict, { ok: false, complete: true });
assert.equal(results, detailRows + 1, 'one duplicate master record and one ambiguous reference per detail record');
assert.ok(outputBytes > constants.MAX_STRING_LENGTH);
assert.ok(outputCodeUnits > constants.MAX_STRING_LENGTH, 'one JavaScript string cannot hold this report');

console.log(JSON.stringify({
  node: process.version,
  sink: 'byte and finding counters',
  inputBytes: { master: Buffer.byteLength(masterCsv), detail: Buffer.byteLength(detailCsv) },
  detailRows,
  results,
  chunks,
  maxChunkBytes,
  outputBytes,
  outputCodeUnits,
  nodeMaxStringCodeUnits: constants.MAX_STRING_LENGTH,
  elapsedMs,
  verdict,
}, null, 2));
