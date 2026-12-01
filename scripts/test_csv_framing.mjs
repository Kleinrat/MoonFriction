import assert from 'node:assert/strict';
import {
  finish_csv_stream, open_csv_stream_dialect, push_csv_chunk, validate_mixed_json,
} from '../_build/js/release/build/src/api/api.js';

const args = process.argv.slice(2);
if (args.length > 1 || (args.length && args[0] !== '--full')) {
  throw Error('Usage: node scripts/test_csv_framing.mjs [--full]');
}
const casesPerMode = args.length ? 6000 : 500;
const tokens = ['x', '\\', '"', '\n', '\r', ',', ' ', '#', '🙂'];
let seed = 888;
function nextIndex(limit) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  return Math.floor(seed / 4294967296 * limit);
}

// Nonempty cells fail this enum, exposing their logical row and physical span.
const schema = {fields: [{name: 'v', constraints: {enum: ['OK']}}]};
const schemaText = JSON.stringify(schema);
function diagnostics(report) {
  return report.errors.map(e => [e.code, e.row, e.field,
    e.source?.path, e.source?.startLine, e.source?.endLine]);
}

for (const doubleQuote of [false, true]) {
  const dialect = {escapeChar: '\\', doubleQuote, commentChar: '#', skipInitialSpace: true};
  const dialectText = JSON.stringify(dialect);
  const descriptor = JSON.stringify({resources: [{name: 't', path: 'a.csv', schema, dialect}]});
  for (let i = 0; i < casesPerMode; i++) {
    const caseSeed = seed;
    let data = 'v\n';
    const length = 1 + nextIndex(15);
    for (let j = 0; j < length; j++) data += tokens[nextIndex(tokens.length)];
    const context = `case=${i} seed=${caseSeed} doubleQuote=${doubleQuote} input=${JSON.stringify(data)}`;
    const input = JSON.stringify([{name: 't', parts: [data]}]);
    const batch = JSON.parse(validate_mixed_json(descriptor, input));
    const session = open_csv_stream_dialect(schemaText, 'a.csv', dialectText, 50);
    for (const scalar of data) {
      if (!push_csv_chunk(session, scalar)) break;
    }
    const stream = JSON.parse(finish_csv_stream(session));
    assert.deepEqual(diagnostics(stream), diagnostics(batch), context);
    assert.equal(stream.ok, batch.ok, context);
    assert.equal(stream.complete, !batch.errors.some(e => e.code === 'csv'), context);
    if (batch.ok) assert.equal(stream.rows, batch.resources[0].rows, context);
  }
}
console.log(`CSV framing: ${2 * casesPerMode} seeded batch/stream cases with single-scalar chunks passed.`);
