// Grouping by a short key must not keep the entire decoded CSV chunk alive.
// Compare two independent Node heaps with identical keys and different padding.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath, pathToFileURL} from 'node:url';

const rowCount = 1250;
const keyBytes = 18;
const compactWidth = 80;
const wideWidth = 60000;
const self = fileURLToPath(import.meta.url);
const defaultApi = fileURLToPath(new URL('../_build/js/release/build/src/api/api.js', import.meta.url));

function cleanHeap() {
  global.gc();
  return process.memoryUsage().heapUsed;
}

async function probe(apiPath, width, shape) {
  const {open_group_count_csv, push_csv_chunk, finish_csv_stream, compare_group_count_streams} =
    await import(pathToFileURL(apiPath));
  const input = Buffer.alloc(width, 0x61);
  const quoted = shape === 'quoted-multiline';
  if (quoted) {
    input.write('"', 0);
    input.write('","', keyBytes + 1);
    input.write('\r\n""', Math.floor(width / 2));
    input.write('"\r\n', width - 3);
  } else {
    input[keyBytes] = 44;
    input[width - 1] = 10;
  }
  const initial = cleanHeap();
  const session = open_group_count_csv('generated.csv', '["id"]');
  assert.ok(push_csv_chunk(session, 'id,payload\n'));
  for (let i = 0; i < rowCount; i++) {
    input.write(String(i).padStart(keyBytes, '0'), quoted ? 1 : 0, keyBytes, 'ascii');
    assert.ok(push_csv_chunk(session, input.toString('utf8')));
  }
  const retained = cleanHeap() - initial;
  // Consume the snapshot after collecting so the live keys cannot be optimized away.
  assert.ok(JSON.parse(finish_csv_stream(session)).complete);
  const {report} = JSON.parse(compare_group_count_streams(session, session, 1, 0));
  assert.equal(report.unchanged_groups, rowCount);
  assert.equal(report.old_rows, rowCount);
  return retained;
}

function run(apiPath, width, shape) {
  const result = spawnSync(process.execPath, ['--expose-gc', self, '--probe', apiPath, String(width), shape],
    {encoding:'utf8'});
  assert.equal(result.status, 0, result.stderr);
  const retained = Number(result.stdout.trim());
  assert.ok(Number.isFinite(retained), 'expected a retained byte count');
  return retained;
}

if (process.argv[2] === '--probe') {
  console.log(await probe(process.argv[3], Number(process.argv[4]), process.argv[5]));
} else {
  const api = process.argv[2] ?? defaultApi;
  for (const shape of ['plain', 'quoted-multiline']) {
    const compact = run(api, compactWidth, shape);
    const wide = run(api, wideWidth, shape);
    const added = rowCount * (wideWidth - compactWidth);
    const fraction = (wide - compact) / added;
    console.log(JSON.stringify({shape, row_count:rowCount, compact_heap_bytes:compact, wide_heap_bytes:wide,
      extra_input_bytes:added, retained_fraction_of_extra_input:Number(fraction.toFixed(4))}));
    // A shared backing string retains nearly all padding. Allow a quarter of
    // the added input for V8 heap variation, independent of runtime speed or RSS.
    assert.ok(fraction < 0.25, shape + ' keys kept at least a quarter of the extra unselected payload alive');
  }
}
