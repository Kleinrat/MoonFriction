import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';

const cli = fileURLToPath(new URL('cli.mjs', import.meta.url));
const dir = mkdtempSync(join(tmpdir(), 'moonfriction-portable-'));
const file = name => join(dir, name);
const read = name => readFileSync(file(name));
const metadata = bytes => ({
  bytes: bytes.length, hash: 'sha256:' + createHash('sha256').update(bytes).digest('hex'),
});
const day = (name, format, constraints) => ({name, type: 'date', format, constraints});
const week = day('week', '%U');
const mixed = '%G-W%V-%u %W';
const source = {name: 'events', path: 'events.csv', schema: {fields: [week]}};
const descriptor = 'datapackage.json';
let runs = 0;
function run(status, ...args) {
  const result = spawnSync(process.execPath, [cli, ...args], {
    cwd: dir, encoding: 'utf8', timeout: 30000,
  });
  if (result.error) throw result.error;
  runs++;
  assert.equal(result.status, status, args.join(' ') + '\n' + result.stderr + result.stdout);
  const report = JSON.parse(status === 2 ? result.stderr : result.stdout);
  assert.equal(report.ok, status === 0);
  assert(!readdirSync(dir).some(name => name.startsWith('.moonfriction-')));
  return report;
}
function fixture(resources, files) {
  for (const [name, data] of Object.entries(files)) writeFileSync(file(name), data);
  writeFileSync(file(descriptor), JSON.stringify({resources}));
}
function convert(dest, rows) {
  const before = read(descriptor);
  const report = run(0, 'export', descriptor, dest, '--portable-dates');
  assert.deepEqual(read(descriptor), before);
  const output = dest + '/' + descriptor;
  const checked = run(0, 'validate', output, '--strict');
  assert.deepEqual(checked.resources, [{name: 'events', rows}]);
  return [JSON.parse(read(output)).resources[0], report.portableDates];
}
function refuse(reason, ...flags) {
  const status = typeof reason === 'string' ? 1 : 2;
  const report = run(status, 'export', descriptor, 'rejected', '--portable-dates', ...flags);
  if (status === 1) assert.equal(report.errors[0].code, reason);
  else assert.match(report.error, reason);
  assert(!existsSync(file('rejected')));
}

try {
  // A literal %%e must survive. In %%%e only the trailing directive changes.
  const raw = Buffer.from('\uFEFFday,lit,esc\r\n2024-02- 9,2024-02-29%e,2024-02-% 9');
  const days = {...source, ...metadata(raw), schema: {fields: [
    day('day', '%Y-%m-%e'), day('lit', '%Y-%m-%d%%e'), day('esc', '%Y-%m-%%%e'),
  ]}};
  fixture([days], {'events.csv': raw});
  const [converted, changed] = convert('days', 1);
  assert.deepEqual(converted.schema.fields.map(f => f.format),
    ['%Y-%m-%d', '%Y-%m-%d%%e', '%Y-%m-%%%d']);
  assert.deepEqual(changed.map(f => f.field), ['day', 'esc']);
  assert.deepEqual(read('days/events.csv'), raw);
  assert.equal(converted.hash, days.hash);
  assert.equal(converted.bytes, days.bytes);
  assert.deepEqual(read('events.csv'), raw);

  const csv = Buffer.from("week|mixed|label\r\n05|2024-W09-4 00|'雪,\n跨\"行'\r\n" +
    '00|2015-W01-2 53|0004\r\nNA|NA|00', 'utf16le');
  const fields = [
    day('week', '%U', {minimum: '00', maximum: '53', enum: ['00', '05', '53']}),
    day('mixed', mixed, {minimum: '2024-W09-4 00', maximum: '2015-W01-2 53',
      enum: ['2024-W09-4 00', '2015-W01-2 53']}),
    {name: 'label', type: 'string'},
  ];
  const weeks = {...source, ...metadata(csv), encoding: 'utf-16le',
    dialect: {delimiter: '|', quoteChar: "'"}, schema: {fields, missingValues: ['NA']}};
  fixture([weeks], {'events.csv': csv});
  const [out, changes] = convert('weeks', 3);
  const expected = Buffer.from('week,mixed,label\r\n1900-01-01,1900-01-04,"雪,\n跨""行"\r\n' +
    '1900-01-01,1901-01-01,0004\r\nNA,NA,00\r\n');
  assert.deepEqual(read('weeks/events.csv'), expected);
  assert.deepEqual(read('events.csv'), csv);
  assert.deepEqual(changes.map(f => f.field), ['week', 'mixed']);
  assert.deepEqual(out, {...source, ...metadata(expected), encoding: 'utf-8', schema: {
    missingValues: ['NA'], fields: [
      day('week', 'default', {minimum: '1900-01-01', maximum: '1900-01-01', enum: ['1900-01-01']}),
      day('mixed', 'default', {minimum: '1900-01-04', maximum: '1901-01-01',
        enum: ['1900-01-04', '1901-01-01']}),
      fields[2],
    ],
  }});
  assert.match(run(2, 'export', descriptor, 'weeks', '--portable-dates').error, /already exists/);
  assert.deepEqual(read('weeks/events.csv'), expected);
  refuse(/local export/, '--allow-remote');
  refuse(/local export/, '--profile-schemas', 'missing.json');
  fixture([{...weeks, bytes: csv.length + 1}], {});
  refuse(/size does not match/);
  fixture([{...weeks, hash: 'sha256:' + '0'.repeat(64)}], {});
  refuse(/checksum does not match/);

  // Each headerless fragment has its own first data row, including a one-row file.
  const parts = {'a.csv': '00|001\n53|002', 'b.csv': '05|003'};
  fixture([{...source, path: Object.keys(parts), dialect: {header: false, delimiter: '|'},
    schema: {fields: [week, fields[2]]}, ...metadata(Buffer.from(Object.values(parts).join('')))}], parts);
  const [shards] = convert('shards', 3);
  const a = read('shards/a.csv'), b = read('shards/b.csv');
  assert.equal(a.toString(), 'week,label\r\n1900-01-01,001\r\n1900-01-01,002\r\n');
  assert.equal(b.toString(), 'week,label\r\n1900-01-01,003\r\n');
  assert.deepEqual({hash: shards.hash, bytes: shards.bytes}, metadata(Buffer.concat([a, b])));

  fixture([source, {...source, name: 'alias', path: './events.csv'}], {'events.csv': 'week\n05'});
  refuse(/distinct local resource paths/);
  fixture([{...source, schema: {fields: [week], missingValues: ['1900-01-01']}}], {});
  refuse(/collides with a missing value/);
  fixture([source], {'events.csv': 'week\n05\n54'});
  refuse('type');
  fixture([{...source, schema: {fields: [day('week', mixed, {minimum: '2024-W09-4 11'})]}}],
    {'events.csv': 'week\n2024-W09-4 00'});
  refuse('minimum');
  fixture([{...source, schema: {fields: [{name: 'week', type: 'datetime', format: '%U %H:%M:%S'}]}}],
    {'events.csv': 'week\n05 09:08:07'});
  refuse(/explicit calendar date/);
  fixture([{...source, schema:'external.json'}], {
    'external.json': JSON.stringify({fields:[{name:'x',type:'string',constraints:{pattern:'\\p{L}+'}}]}),
  });
  const preview = run(0, 'inspect', descriptor);
  assert.match(preview.patternExportHint, /--python-patterns/);
  assert.deepEqual(preview.patternChecks, [{resource:'events',field:'x',pythonExport:'convertible'}]);
  fixture([{...source,schema: {fields: [
    {name: 'sku', type: 'string', constraints: {pattern: '[A-Z-[IO]]{2}\\d{2}'}}]}}], {});
  const [sku] = run(0, 'inspect', descriptor).patternChecks;
  assert.equal(sku.field, 'sku');
  assert.equal(sku.pythonExport, 'convertible');
  assert.match(sku.review, /subtraction/);
  // Canonicalize a resolved schema only in the new directory. Preserve
  // extension number tokens even outside Number.MAX_SAFE_INTEGER.
  const schema = JSON.stringify({fields: [week, {name: 'code', type: 'string',
    constraints: {pattern: '\\p{IsBASIC-LATIN}+'}}]});
  fixture([{...source, schema: 'rules.json'}], {
    'rules.json': schema.slice(0, -1) + ',"custom":9007199254740993}',
    'events.csv': 'week,code\n05,ABC\n',
  });
  const original = read('rules.json');
  const flags = ['--python-patterns', '--normalize-pattern-blocks', '--portable-dates'];
  for (const bad of [['--portable-patterns', '--python-patterns'], ['--normalize-pattern-blocks'],
    ['--python-patterns', '--allow-remote'], ['--python-patterns', '--python-patterns']]) {
    run(2, 'export', descriptor, 'invalid', ...bad);
    assert(!existsSync(file('invalid')));
  }
  run(1, 'export', descriptor, 'invalid', '--python-patterns');
  assert(!existsSync(file('invalid')));
  const combined = run(0, 'export', descriptor, 'both', ...flags);
  assert.deepEqual(combined.patternExport.normalizedBlocks, [{resource:'events', field:'code'}]);
  assert.equal(combined.portableDates.length, 1);
  assert.match(read('both/' + descriptor).toString(), /"custom":9007199254740993/);
  assert.deepEqual(read('rules.json'), original);
  run(0, 'validate', 'both/' + descriptor, '--pattern-mode', 'python');
  run(1, 'validate', 'both/' + descriptor, '--strict');
  writeFileSync(file('both/events.csv'), 'week,code\n1900-01-01,"ABC\n"\n');
  // Basic Latin includes LF. An absolute end must still allow it when the
  // constraint explicitly consumes it. A non-ASCII letter must fail.
  run(0, 'validate', 'both/' + descriptor, '--pattern-mode', 'python');
  writeFileSync(file('both/events.csv'), 'week,code\n1900-01-01,"ABC中"\n');
  const badRow = run(1, 'validate', 'both/' + descriptor, '--pattern-mode', 'python');
  assert.equal(badRow.errors[0].code, 'pattern');
  assert.equal(badRow.errors[0].field, 'code');
  console.log('Portable date and pattern guards passed (' + runs + ' CLI invocations)');
} finally {
  rmSync(dir, {recursive: true, force: true});
}
