import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtemp, open, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {compareCsvCounts} from './cli.mjs';
import {
  compare_group_count_streams, finish_csv_stream, open_group_count_csv, push_csv_chunk,
} from '../_build/js/release/build/src/api/api.js';

const cli = fileURLToPath(new URL('cli.mjs', import.meta.url));
const dir = await mkdtemp(path.join(tmpdir(), 'mf-counts-'));
const oldFile = path.join(dir, 'old.csv');
const newFile = path.join(dir, 'new.csv');
const groups = ['--group', 'trip_id', '--group', 'direction'];
const args = [oldFile, newFile, ...groups];

function run(expected, ...argv) {
  const result = spawnSync(process.execPath, ['--max-old-space-size=48', cli, 'csv', 'counts', ...argv],
    {encoding:'utf8'});
  assert.equal(result.status, expected, result.stderr);
  assert.equal(expected === 2 ? result.stdout : result.stderr, '');
  const report = JSON.parse(expected === 2 ? result.stderr : result.stdout);
  assert.equal(report.complete, expected !== 2);
  assert.equal(report.ok, expected === 0);
  if (expected === 2) assert.ok(!('report' in report));
  return report;
}

try {
  const key = '"茶\r\n🙂"';
  await writeFile(oldFile, '\uFEFFtrip_id,direction\r\n' + [key+',1',key+',1','1,0','001,0'].join('\r\n'));
  await writeFile(newFile, 'direction,trip_id\n' + ['0,001', '0,1', '1,'+key].join('\n'));
  const apiSession = open_group_count_csv('input.csv', '["trip_id"]');
  push_csv_chunk(apiSession, 'trip_id\nT1\n');
  const compareSelf = () => JSON.parse(compare_group_count_streams(apiSession, apiSession, 1, 0));
  assert.equal(compareSelf().complete, false);
  assert.equal(JSON.parse(finish_csv_stream(apiSession)).complete, true);
  assert.equal(compareSelf().report.old_rows, 1);
  assert.equal(push_csv_chunk(apiSession, 'T2'), false);
  assert.equal(compareSelf().complete, false);
  const outcome = run(1, ...args);
  assert.equal(outcome.report.alert_count, 1);
  assert.deepEqual(outcome.report.changes[0].key, ['茶\r\n🙂','1']);
  for (const blockSize of [1, 2, 5]) {
    assert.deepEqual(await compareCsvCounts(args, blockSize), outcome);
  }
  assert.deepEqual(run(0, newFile, newFile, ...groups).report.changes, []);
  assert.equal(run(0, ...args, '--min-drop', '2').report.changes[0].alert, false);
  for (const extra of [['--min-drop', '0'], ['--min-drop-percent', '101'],
                       ['--min-drop','2','--min-drop','3'], ['--min-drop-percent','0.5'],
                       ['--group'], ['--group', 'trip_id']]) {
    run(2, ...args, ...extra);
  }
  await writeFile(newFile, 'direction,trip_id\n"both\nways",\n');
  const invalid = run(2, ...args).errors[0];
  assert.equal(invalid.row, 1);
  assert.deepEqual(invalid.source, {path:newFile,startLine:2,endLine:3});
  await writeFile(newFile, 'direction,trip_id\n1,"open');
  assert.equal(run(2, ...args).errors[0].code, 'csv');
  await writeFile(newFile, Buffer.from([0x74,0xc3]));
  assert.ok(run(2, ...args).message.includes(newFile));

  // Keys that look like flags are literal column names in the attached form.
  await writeFile(oldFile, 'shop,--id,--min-drop\nA,001,x\nA,001,x\n');
  await writeFile(newFile, '--min-drop,--id,shop\nx,001,A\n');
  const literal = [oldFile, newFile, '--group', 'shop', '--group=--id', '--group=--min-drop'];
  const flagged = run(1, ...literal).report;
  assert.deepEqual(flagged.group_by, ['shop','--id','--min-drop']);
  assert.deepEqual(flagged.changes[0].key, ['A','001','x']);
  assert.equal(run(0, ...literal, '--min-drop', '2').report.alert_count, 0);
  run(2, oldFile, newFile, '--group=');
  run(2, oldFile, newFile, '--group', '--min-drop', '2');

  // Quoted records span multiple reads. A quote inside either a key or the
  // ignored notes still has to follow CSV syntax.
  const quotedHeader = 'trip_id,direction,note\r\n';
  const hugeNote = '"start,' + '路'.repeat(75000) + '\r\n""end"""\r\n';
  const longRow = '"id""\r\n🚍","D,1",' + hugeNote;
  await writeFile(oldFile, quotedHeader + longRow.repeat(2) + 'last,W,"end"');
  await writeFile(newFile, quotedHeader + longRow + 'last,W,"end"');
  const expected = run(1, ...args);
  assert.equal(expected.report.old_rows, 3);
  assert.equal(expected.report.new_rows, 2);
  assert.equal(expected.report.changes.length, 1);
  const [change] = expected.report.changes;
  assert.deepEqual(change.key, ['id"\r\n🚍', 'D,1']);
  assert.deepEqual([change.old_count, change.new_count], [2, 1]);
  for (const blockSize of [4095, 65536]) {
    assert.deepEqual(await compareCsvCounts(args, blockSize), expected);
  }
  const noteArgs = [oldFile, newFile, '--group', 'note'];
  const byNote = run(1, ...noteArgs);
  const [noteChange] = byNote.report.changes;
  assert.deepEqual(noteChange.key, ['start,' + '路'.repeat(75000) + '\r\n"end"']);
  assert.equal(byNote.report.changes.length, 1);
  assert.deepEqual([noteChange.old_count, noteChange.new_count], [2, 1]);
  assert.deepEqual(await compareCsvCounts(noteArgs, 4095), byNote);
  for (const [badRow, code, endLine] of [
    ['I,E,"end\r\nnote"oops\n', 'csv', 5],
    ['I,E,unexpected"quote\n', 'csv', 4],
    ['I,E,"open\r\nnote', 'csv', 5],
    ['I,E,"open\r\nnote\r\n', 'csv', 5],
    ['I,E,"open\r', 'csv', 4],
    ['I,E,"closed",extra\r\n', 'group-count', 4],
  ]) {
    await writeFile(newFile, quotedHeader + '1,E,"first\r\nrest"\r\n' + badRow);
    const failure = run(2, ...args);
    assert.equal(failure.errors[0].code, code);
    assert.equal(failure.errors[0].row, 2);
    assert.deepEqual(failure.errors[0].source, {path:newFile, startLine:4, endLine});
    assert.deepEqual(await compareCsvCounts(args, 4095), failure);
  }

  // Exercise the same grouping on a file larger than the in-memory lookup limit.
  const writer = await open(oldFile, 'w');
  try {
    await writer.write('trip_id,payload\n');
    const block = ('001,' + 'x'.repeat(1020) + '\n').repeat(1024);
    for (let i = 0; i < 17; i++) await writer.write(block);
  } finally {
    await writer.close();
  }
  await writeFile(newFile, 'trip_id,payload\n001,x\n');
  const large = run(1, oldFile, newFile, '--group', 'trip_id').report;
  assert.equal(large.old_rows, 17408);
  assert.equal(large.changes[0].new_count, 1);
  console.log('Grouped counts passed one-byte UTF-8 chunks, multiline keys, invalid input and a 17 MiB file.');
} finally {
  await rm(dir,{recursive:true,force:true});
}
