// Full and selected-column reads must agree on syntax, line spans and record
// limits, including when a skipped cell exceeds a buffer or breaks CSV quoting.
import assert from 'node:assert/strict';
import {open_record_scan, open_projected_scan, push_csv_chunk, finish_csv_stream}
  from '../_build/js/release/build/src/api/api.js';

function read(chunks, limit, selection) {
  let header, rows = [];
  const onHeader = cells => {header = cells;};
  const onRow = (...args) => rows.push(args);
  const parser = selection ?
    open_projected_scan('table', limit, selection, onHeader, onRow) :
    open_record_scan('table', limit, onHeader, onRow);
  for (const part of chunks) if (!push_csv_chunk(parser, part)) break;
  return {header, rows, result:JSON.parse(finish_csv_stream(parser))};
}
let checks = 0;
function verify(text, limit, complete) {
  const baseline = read([text], limit);
  assert.equal(baseline.result.complete, complete, text.slice(0, 60));
  for (const [cells] of baseline.rows) cells[1] = '';
  const spans = Array.from(text);
  for (let i=0; i<=spans.length; i++) {
    const chunks = [spans.slice(0,i).join(''), spans.slice(i).join('')];
    assert.deepEqual(read(chunks, limit, ['id', 'p']), baseline);
    checks++;
  }
}
const h = 'id,note,p\r\n';
const body = 'a,"a\r\nb""!",p\r\n"x""q",中文,😀\rz,,end';
verify(h + body, 256, true);
assert.deepEqual(read([h + body], 256, ['id','p']).rows, [
  [['a','','p'], 2, 3, 1], [['x"q','','😀'], 4, 4, 2], [['z','','end'], 5, 5, 3],
]);
for (const ending of ['a,"x"q,b','a,bad"quote,c','a,"open,b\n','a,c\n','a,x,b,\r\n']) {
  verify(h + 'x,,y\r\n' + ending, 256, false);
}
// The limit counts Unicode scalars, including CR but excluding a following LF.
verify(h + '1,' + '😀'.repeat(15) + ',2\r\n', 20, true);
verify(h + '1,' + '😀'.repeat(16) + ',2\r\n', 20, false);
verify(h + '1,"' + 'a'.repeat(18) + '",2', 20, false);
assert.equal(read([h], 256, ['unknown']).result.complete, false);
console.log('Selected and full CSV records agree for ' + checks + ' chunk splits.');
