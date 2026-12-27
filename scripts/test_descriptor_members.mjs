import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {loadBundle} from './cli.mjs';
import {is_descriptor_json} from '../_build/js/release/build/src/api/api.js';

const cli = join(import.meta.dirname, 'cli.mjs');
const dir = mkdtempSync(join(tmpdir(), 'moonfriction-members-'));
const write = (name, text) => writeFileSync(join(dir, name), text);
const schema = '{"fields":[{"name":"id","type":"string"}]}';
const repeated = '{"fields":[{"name":"id","type":"integer","t\\u0079pe":"string"}]}';
const dialect = '{"delimiter":","}';
const profiles = '{"inventory":{"type":"object"}}';
const pack = '{"resources":[{"name":"items","path":"items.csv","schema":"schema.json","dialect":"dialect.json"}]}';
const profiled = '{"profile":"inventory",' + pack.slice(1);
const profileOptions = ['--profile-schemas', 'profiles.json'];

function run(status, command, ...args) {
  const result = spawnSync(process.execPath, [cli, command, 'datapackage.json', ...args],
    {cwd: dir, encoding: 'utf8', timeout: 30000});
  if (result.error) throw result.error;
  assert.equal(result.status, status, command + ' ' + result.stdout + result.stderr);
  assert.equal(status === 2 ? result.stdout : result.stderr, '');
  const report = JSON.parse(status === 2 ? result.stderr : result.stdout);
  assert.equal(report.ok, status === 0);
  return report;
}

function reject(field, command, ...args) {
  const [error] = run(1, command, ...args).errors;
  const resource = field === 'schema' || field === 'dialect' ? 'items' : '';
  assert.deepEqual([error.code, error.resource, error.row, error.field],
    [field ? 'descriptor' : 'json', resource, 0, field]);
  if (field) assert.match(error.message, /duplicate member/i);
  if (command.startsWith('export')) assert(!existsSync(join(dir, args[0])));
}

try {
  assert(is_descriptor_json('null'));
  assert(!is_descriptor_json(''));
  assert(!is_descriptor_json('{"😀":1,"\\ud83d\\ude00":2}'));
  write('items.csv', 'id\nx\n');
  write('rows.json', '[{"id":"x"}]');
  write('schema.json', schema);
  write('dialect.json', dialect);
  write('profiles.json', profiles);
  for (const ambiguous of [
    pack.replace('"schema.json"', repeated),
    pack.replace('"path":', '"path":"other.csv","p\\u0061th":'),
  ]) {
    write('datapackage.json', ambiguous);
    reject('', 'inspect');
    reject('', 'validate-json', 'items=rows.json');
    reject('', 'validate');
  }

  for (const [field, invalid, valid] of [
    ['schema', repeated, schema],
    ['dialect', '{"delimiter":";","delimiter":","}', dialect],
  ]) {
    write(field + '.json', invalid);
    write('datapackage.json', pack);
    reject(field, 'inspect');
    reject(field, 'validate-json', 'items=rows.json');
    reject(field, 'plan');
    reject(field, 'validate');
    reject(field, 'export', 'invalid');
    reject(field, 'export-package', 'invalid');
    run(0, 'inspect-package'); // Reads only the manifest, not its referenced files.
    write('datapackage.json', profiled);
    reject(field, 'validate', ...profileOptions);
    reject(field, 'export-package', 'invalid', ...profileOptions);
    write(field + '.json', valid);
  }

  run(0, 'validate', ...profileOptions);
  for (const invalid of [
    '{"inventory":{"type":"array"},"inv\\u0065ntory":{"type":"object"}}',
    '{"inventory":{"type":"array","type":"object"}}',
  ]) {
    write('profiles.json', invalid);
    reject('profile', 'inspect-package', ...profileOptions);
    reject('profile', 'plan', ...profileOptions);
    reject('profile', 'validate', ...profileOptions);
    reject('profile', 'export-package', 'invalid', ...profileOptions);
  }
  for (const invalid of ['{"unterminated', 'null']) {
    write('profiles.json', invalid);
    assert(run(2, 'validate', ...profileOptions).error);
  }

  // A fetched profile goes through the same checks. No network is needed.
  const profileUrl = 'https://example.invalid/profile.json';
  write('datapackage.json', profiled.replace('inventory', profileUrl));
  const fetch = globalThis.fetch;
  try {
    globalThis.fetch = async url => {
      assert.equal(url.href, profileUrl);
      return new Response('{"type":"array","type":"object"}');
    };
    const {report} = await loadBundle(join(dir, 'datapackage.json'), {allowRemote: true});
    assert.equal(report.ok, false);
    assert.equal(report.errors[0].field, 'profile');
    assert.match(report.errors[0].message, /duplicate member/i);
  } finally {
    globalThis.fetch = fetch;
  }

  const nested = depth => '['.repeat(depth) + '-1.00000000000000001' + ']'.repeat(depth);
  const note = JSON.stringify('{"name":1,"name":2}');
  write('datapackage.json', '{"note":9007199254740993,' + pack.slice(1));
  write('schema.json', '{"note":' + nested(80) + ',"description":' + note + ',' + schema.slice(1));
  run(0, 'validate-json', 'items=rows.json');
  run(0, 'export', 'expanded');
  const expanded = readFileSync(join(dir, 'expanded', 'datapackage.json'), 'utf8');
  assert(expanded.includes('"note":9007199254740993'));
  assert(expanded.includes(nested(80)));
  assert(expanded.includes(note));

  write('schema.json', '{"note":' + nested(50000) + ',' + schema.slice(1));
  const [failure] = run(1, 'validate').errors;
  assert.equal(failure.field, 'schema');
  assert.match(failure.message, /nesting/);
  console.log('Descriptor members checked across inspection, validation, planning and export.');
} finally {
  rmSync(dir, {recursive: true, force: true});
}
