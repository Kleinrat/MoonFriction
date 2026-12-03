// Profile a single scan using the same MoonBit stream API and default 64 KiB
// chunks as the CLI. This instrumented run is separate from end-to-end timing.
import {createReadStream} from 'node:fs';
import {performance} from 'node:perf_hooks';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [cli, oldFile, newFile, groups, minDrop, minPercent] = process.argv.slice(2);
const compiled = path.resolve(path.dirname(cli), '../_build/js/release/build/src/api/api.js');
const api = await import(pathToFileURL(compiled));
const phases = {decode:0, parse_and_count:0, finish:0};
const sessions = [];
const start = performance.now();
for (const file of [oldFile, newFile]) {
  const decoder = new TextDecoder('utf-8', {fatal:true});
  const session = api.open_group_count_csv(file, groups);
  sessions.push(session);
  for await (const bytes of createReadStream(file, {highWaterMark:65536})) {
    const before = performance.now();
    const text = decoder.decode(bytes, {stream:true});
    const decoded = performance.now();
    if (!api.push_csv_chunk(session, text)) throw Error('Incomplete input: ' + file);
    phases.decode += decoded - before;
    phases.parse_and_count += performance.now() - decoded;
  }
  const before = performance.now();
  api.push_csv_chunk(session, decoder.decode());
  if (!JSON.parse(api.finish_csv_stream(session)).complete) throw Error('Incomplete input: ' + file);
  phases.finish += performance.now() - before;
}
const scanned = performance.now();
const json = api.compare_group_count_streams(...sessions, Number(minDrop), Number(minPercent));
const compared = performance.now();
const parsed = JSON.parse(json);
if (!parsed.complete) throw Error('Incomplete grouped count comparison');
JSON.stringify(parsed);
const end = performance.now();
phases.read_and_loop_other = scanned - start - phases.decode - phases.parse_and_count - phases.finish;
phases.compare_and_encode = compared - scanned;
phases.host_json = end - compared;
phases.total = end - start;
console.log(JSON.stringify(Object.fromEntries(Object.entries(phases).map(([key,value]) => [key, Number(value.toFixed(2))]))));
