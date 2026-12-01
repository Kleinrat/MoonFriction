import {createInterface} from 'node:readline';
import {
  open_csv_normalizer, push_csv_chunk, finish_csv_stream,
} from '../_build/js/release/build/src/api/api.js';

function normalize(text, dialect, chunkSize) {
  const bytes = Buffer.from(text, 'utf8');
  const decoder = new TextDecoder('utf-8', {fatal: true});
  const rows = [];
  const session = open_csv_normalizer('source.csv', JSON.stringify(dialect), row => rows.push(row));
  let ok = true;
  for (let i = 0; ok && i < bytes.length; i += chunkSize) {
    const chunk = decoder.decode(bytes.subarray(i, i + chunkSize), {stream: true});
    ok = push_csv_chunk(session, chunk);
  }
  if (ok) push_csv_chunk(session, decoder.decode());
  return {report: JSON.parse(finish_csv_stream(session)), csv: rows.join('')};
}

for await (const line of createInterface({input: process.stdin})) {
  const {text, dialect, chunkSize} = JSON.parse(line);
  const result = normalize(text, dialect, chunkSize);
  if (result.report.ok) {
    const again = normalize(result.csv, {header: dialect.header}, 3);
    if (again.csv !== result.csv || JSON.stringify(again.report) !== JSON.stringify(result.report)) {
      throw new Error('Canonical output or record counts changed on the second pass: ' + line);
    }
  }
  console.log(JSON.stringify(result));
}
