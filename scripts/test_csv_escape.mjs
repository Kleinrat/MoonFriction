import assert from 'node:assert/strict';
import {readFile, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {loadBundle, validateStream} from './cli.mjs';

const casesPath = process.argv[2];
const cases = JSON.parse(await readFile(casesPath, 'utf8'));
const file = name => path.join(path.dirname(casesPath), name);
const chunks = [1, 2, 7, 65536];
const descriptor = {resources: [{
  name: 'data', path: 'data.csv', schema: 'schema.json', dialect: 'dialect.json',
}]};
await writeFile(file('datapackage.json'), JSON.stringify(descriptor));

function diagnostics(report) {
  return report.errors.map(e => [e.code, e.row, e.field, e.source.startLine, e.source.endLine]);
}

for (const item of cases) {
  await Promise.all([
    writeFile(file('data.csv'), item.data),
    writeFile(file('dialect.json'), JSON.stringify(item.dialect)),
    writeFile(file('schema.json'), JSON.stringify(item.schema)),
  ]);
  const batch = (await loadBundle(file('datapackage.json'))).report;
  assert.equal(batch.ok, item.errors.length === 0, item.name + ': ' + JSON.stringify(batch));
  assert.deepEqual(diagnostics(batch), item.errors, item.name + ' package diagnostics');
  if (batch.ok) assert.equal(batch.resources[0].rows, item.rows, item.name);

  for (const chunk of chunks) {
    const stream = await validateStream(file('schema.json'), file('data.csv'),
      ['--dialect', file('dialect.json')], chunk);
    const label = item.name + ' at ' + chunk + ' bytes';
    assert.equal(stream.ok, item.errors.length === 0, label);
    assert.equal(stream.complete, !item.fatal, label);
    assert.equal(stream.rows, item.rows, label);
    if (!item.fatal) assert.equal(stream.error_count, item.errors.length, label);
    assert.deepEqual(diagnostics(stream), item.errors, label);
  }
}
console.log('Python csv oracle:', cases.length, 'cases, package validation and streams at',
  chunks.join('/'), 'bytes; cell constraints, error counts and physical lines match.');
