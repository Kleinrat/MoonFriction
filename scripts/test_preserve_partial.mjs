// Run after sh scripts/build.sh. The command writes only to a fresh directory.
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdtemp, readFile, readdir, rm, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {exportBundle, loadBundle} from './cli.mjs';

const cli = fileURLToPath(new URL('./cli.mjs', import.meta.url));
const example = fileURLToPath(new URL('../examples/frictionless-import/datapackage.json', import.meta.url));
const root = await mkdtemp(path.join(tmpdir(), 'moonfriction-preserve-'));
const at = name => path.join(root, name);
const flag = '--preserve-partial';
const options = {exporting: true, preservePartial: true};
function run(status, ...args) {
  const result = spawnSync(process.execPath, [cli, ...args], {cwd: root, encoding: 'utf8'});
  assert.equal(result.status, status, result.stderr + result.stdout);
  const report = JSON.parse(status === 2 ? result.stderr : result.stdout);
  assert.equal(report.ok, status === 0);
  return report;
}

try {
  const plain = run(1, 'export', example, 'blocked');
  assert.deepEqual(plain.errors.map(e => e.field), ['observed', 'route']);
  const copied = run(0, 'export', example, 'copy', flag);
  assert.equal(copied.exportPolicy, 'preserve-partial');
  assert.equal(copied.warning_count, 2);
  assert.deepEqual(copied.warnings.map(w => [w.code, w.source.path, w.source.startLine]),
    [['datetime-no-zone', './events.csv', 2], ['topojson-fragment', './events.csv', 2]]);
  assert.deepEqual(run(0, 'validate', 'copy/datapackage.json').warnings, copied.warnings);
  assert.deepEqual(run(1, 'validate', 'copy/datapackage.json', '--strict').errors, plain.errors);
  for (const file of ['datapackage.json', 'events.csv']) {
    assert.deepEqual(await readFile(at('copy/' + file)), await readFile(path.join(path.dirname(example), file)));
  }
  for (const second of [flag, '--strict', '--compat-frictionless', '--reference-frictionless',
    '--allow-remote', '--portable-dates', '--portable-patterns', '--python-patterns']) {
    run(2, 'export', example, 'blocked', flag, second);
  }
  run(2, 'validate', example, flag);
  await assert.rejects(loadBundle(example, {preservePartial: true}), /local export/);
  await assert.rejects(exportBundle(await loadBundle(example), at('blocked')), /validation-only/);

  // The policy also applies while compiling a referenced schema, before rows
  // are loaded. Keep BOM, relative locators, numeric literals and CRLF intact.
  const doc = at('datapackage.json');
  const stamp = '2024-02-29T11:58:00.1200';
  const shape = {type: 'LineString', arcs: [-1, 42], properties: {name: '河'}};
  const fields = [
    {name: 'at', type: 'datetime', constraints: {minimum: stamp}},
    {name: 'route', type: 'geojson', format: 'topojson', constraints: {enum: [shape]}},
    {name: 'd', type: 'date'},
  ];
  const manifest = {resources: [{name: 'events', path: './in.csv', schema: 'schema.json', dialect: 'dialect.json'}]};
  await writeFile(doc, '\ufeff' + JSON.stringify(manifest) + '\r\n');
  await writeFile(at('schema.json'), JSON.stringify({fields}).replace('42]', '4.2e1]'));
  await writeFile(at('dialect.json'), '{"delimiter":";"}');
  const input = 'at;route;d\r\n' + stamp + ';"' + JSON.stringify(shape).replaceAll('"', '""') + '";2024-02-29\r\n';
  await writeFile(at('in.csv'), input);
  const source = await loadBundle(doc, options);
  assert.equal(source.report.warning_count, 2);
  await exportBundle(source, at('refs'));
  for (const file of ['datapackage.json', 'schema.json', 'dialect.json', 'in.csv']) {
    assert.deepEqual(await readFile(at('refs/' + file)), await readFile(at(file)));
  }
  assert.deepEqual(run(0, 'validate', 'refs/datapackage.json').warnings, source.report.warnings);
  // Corrupting the JS bundle after validation must not publish the staging directory.
  source.files.find(f => f.path === './in.csv').bytes = Buffer.from(input.replace('2024-', '2023-'));
  await assert.rejects(exportBundle(source, at('blocked')), /Staged partial export/);

  // Keep strict checks beyond the two exceptions, including after the first
  // 100 warning samples. Do not use sampled warnings to allow an export.
  await writeFile(at('schema.json'), JSON.stringify({fields: fields.map(({constraints, ...field}) => field)}));
  const topology = {type: 'Topology', arcs: [[[0, 0], [1, 1]]],
    objects: {route: {type: 'LineString', arcs: [1]}}};
  const badTopology = input.replace(JSON.stringify(shape).replaceAll('"', '""'), JSON.stringify(topology).replaceAll('"', '""'));
  for (const [bad, code] of [
    [input.replace('2024-', '2023-'), 'type'],
    [input.replace('-1,42', '-1,2147483648'), 'type'],
    [input.replace('-1,42', '-1,42.000000000000000001'), 'type'],
    [badTopology, 'type'],
    [input.replace('";2024', '"x;2024'), 'csv'],
    [input + input.split('\r\n').slice(1).join('\r\n').repeat(50) + stamp + ';;2024-2-9\r\n', 'type'],
  ]) {
    await writeFile(at('in.csv'), bad);
    const rejected = run(1, 'export', doc, 'blocked', flag);
    assert.deepEqual(rejected.errors.map(e => e.code), [code]);
  }
  assert.equal((await readdir(root)).some(name => name === 'blocked' || name.startsWith('.moonfriction-')), false);
  console.log('Partial export passed: two warnings, strict isolation, byte preservation, staged recheck, six invalid inputs.');
} finally {
  await rm(root, {recursive: true, force: true});
}
