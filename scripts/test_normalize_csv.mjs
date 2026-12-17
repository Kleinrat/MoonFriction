import assert from 'node:assert/strict';
import {execFile} from 'node:child_process';
import {mkdtemp, readFile, readdir, rm, stat, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {promisify} from 'node:util';

const cli = fileURLToPath(new URL('cli.mjs', import.meta.url));
const exec = promisify(execFile);
const dir = await mkdtemp(path.join(tmpdir(), 'moonfriction-normalize-test-'));
const file = name => path.join(dir, name);
async function run(input, output, ...options) {
  try {
    const result = await exec(process.execPath,
      [cli, 'csv', 'normalize', input, output, ...options], {cwd: dir});
    return {...result, status: 0};
  } catch (error) {
    if (typeof error.code !== 'number') throw error;
    return {stdout: error.stdout, stderr: error.stderr, status: error.code};
  }
}
async function noStage() {
  assert(!(await readdir(dir)).some(name => name.startsWith('.moonfriction-normalize-')));
}
try {
  const dialect = '仪器 格式.json';
  await writeFile(file(dialect), JSON.stringify({
    delimiter: '|', escapeChar: '\\', doubleQuote: false, commentChar: '#',
  }));
  const input = '仪器 输入.csv', output = '规范 输出.csv';
  await writeFile(file(input), '\uFEFF# note\r\nid|value\r\n001|p\\|q\r\n2|a,\\\"b\r\n3|two\\\nlines');
  const original = await readFile(file(input));
  const success = await run(input, output, '--dialect', dialect);
  assert.equal(success.status, 0, success.stderr);
  assert.deepEqual(JSON.parse(success.stdout), {ok:true, complete:true, records:4, rows:3, columns:2});
  const expected = 'id,value\r\n001,p|q\r\n2,"a,""b"\r\n3,"two\nlines"\r\n';
  assert.equal(await readFile(file(output), 'utf8'), expected);
  assert.deepEqual(await readFile(file(input)), original);
  assert.equal((await run(input, output, '--dialect', dialect)).status, 2);
  assert.equal(await readFile(file(output), 'utf8'), expected);
  assert.equal((await run(input, input, '--dialect', dialect)).status, 2);
  assert.deepEqual(await readFile(file(input)), original);

  await writeFile(file('headerless.json'), '{"header":false}');
  await writeFile(file('bom.csv'), '\uFEFF\uFEFFname,01');
  assert.equal((await run('bom.csv','bom-out.csv','--dialect','headerless.json')).status, 0);
  assert.equal(await readFile(file('bom-out.csv'),'utf8'), '"\uFEFFname",01\r\n');
  await writeFile(file('empty.csv'), '');
  assert.equal((await run('empty.csv','empty-out.csv')).status, 0);
  assert.equal((await stat(file('empty-out.csv'))).size, 0);

  // The malformed suffix arrives after more than one staging buffer was written.
  const prefix = 'id,value\n' + '7,clean\n'.repeat(16500);
  for (const [suffix, status, code] of [
    [Buffer.from('8,broken,extra'), 1, 'row-width'],
    [Buffer.from('8,"unfinished'), 1, 'csv'],
    [Buffer.from([0xe4, 0xb8]), 2, null],
  ]) {
    await writeFile(file('retry-input.csv'), Buffer.concat([Buffer.from(prefix), suffix]));
    const result = await run('retry-input.csv', 'retry-output.csv');
    assert.equal(result.status, status, result.stderr || result.stdout);
    if (code) {
      assert.equal(result.stderr, '');
      const report = JSON.parse(result.stdout);
      assert.equal(report.complete, false);
      assert.equal(report.errors[0].code, code);
      assert.equal(report.errors[0].source.startLine, 16502);
    } else {
      assert.equal(result.stdout, '');
      assert(JSON.parse(result.stderr).error);
    }
    await assert.rejects(stat(file('retry-output.csv')), {code:'ENOENT'});
    await noStage();
  }
  await writeFile(file('retry-input.csv'), 'id,value\n8,repaired');
  assert.equal((await run('retry-input.csv','retry-output.csv')).status, 0);
  assert.equal(await readFile(file('retry-output.csv'),'utf8'), 'id,value\r\n8,repaired\r\n');

  await writeFile(file('sequences.json'), '{"delimiter":"::","lineTerminator":"<E>"}');
  await writeFile(file('sequences.csv'), 'id::title<E>1::"x::y<E>z"<E>2::a\nb<E>');
  assert.equal((await run('sequences.csv','canonical.csv','--dialect','sequences.json')).status,0);
  assert.equal(await readFile(file('canonical.csv'),'utf8'), 'id,title\r\n1,x::y<E>z\r\n2,"a\nb"\r\n');
  await writeFile(file('invalid.json'), '{"delimiter":""}');
  for (const [source, dest, ...args] of [
    ['empty.csv', 'unused.csv', '--dialect', 'invalid.json'],
    ['empty.csv', 'unused.csv', '--dialect'],
    ['absent.csv', 'unused.csv'],
    ['empty.csv', 'absent-directory/out.csv'],
  ]) {
    const result = await run(source, dest, ...args);
    assert.equal(result.status, 2, result.stderr || result.stdout);
    assert.equal(result.stdout, '');
    assert(JSON.parse(result.stderr).error);
    await assert.rejects(stat(file(dest)), {code:'ENOENT'});
  }
  await writeFile(file('A.csv'), 'value\n' + 'A\n'.repeat(20000));
  await writeFile(file('B.csv'), 'value\n' + 'B\n'.repeat(20000));
  const attempts = await Promise.all(['A','B'].map(letter => run(letter + '.csv','winner.csv')));
  assert.deepEqual(attempts.map(r => r.status).sort(), [0,2]);
  const winner = attempts[0].status === 0 ? 'A' : 'B';
  assert.equal(await readFile(file('winner.csv'),'utf8'), 'value\r\n' + (winner + '\r\n').repeat(20000));
  await noStage();
  console.log('CSV normalization passed for dialects, exact bytes, late errors, retries and competing writers.');
} finally {
  await rm(dir, {recursive:true, force:true});
}
