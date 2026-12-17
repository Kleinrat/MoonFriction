import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdir, mkdtemp, readFile, readdir, rm, symlink, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const action = fileURLToPath(new URL('../action/index.mjs', import.meta.url));
const dir = await mkdtemp(path.join(tmpdir(), 'moonfriction-action-test-'));
const workspace = path.join(dir, 'external checkout');
const file = name => path.join(workspace, name);
function run(status, csv = 'cycles.csv', schema = 'rules.json', dialect = '') {
  const result = spawnSync(process.execPath, [action], {
    cwd: dir, encoding: 'utf8',
    env: {...process.env, PATH: '', GITHUB_WORKSPACE: workspace,
      INPUT_CSV: csv, INPUT_SCHEMA: schema, INPUT_DIALECT: dialect},
  });
  assert.equal(result.status, status, result.stdout + result.stderr);
  assert.equal(result.stderr, '');
  return result.stdout;
}

const rules = {
  fields: [{name: 'i_start', type: 'integer'}, {name: 'i_end', type: 'integer'}, {name: 'note'}],
  'x-moonfriction-rowRules': [{left: 'i_start', op: '<', right: 'i_end'}],
};
try {
  await mkdir(workspace);
  await writeFile(file('rules.json'), JSON.stringify(rules));
  await writeFile(file('cycles.csv'), 'i_start,i_end,note\r\n0,1,"two\nlines"\r\n3,4,ok\r\n');
  const filesBefore = await readdir(workspace);
  assert.match(run(0), /2 data rows/);
  assert.deepEqual(await readdir(workspace), filesBefore);
  const broken = 'i_start,i_end,note\r\n0,1,"two\nlines"\r\n4,4,mutant\r\n';
  await writeFile(file('cycles.csv'), broken);
  const result = run(1);
  assert.match(result, /::error .*file=cycles\.csv,line=4,endLine=4::/);
  assert.match(result, /data row 2, field i_start/);
  assert.match(result, /i_start < i_end.*i_start=4, i_end=4/);
  assert.equal(await readFile(file('cycles.csv'), 'utf8'), broken);

  await writeFile(file('semi.json'), '{"delimiter":";"}');
  await writeFile(file('other.csv'), 'i_start;i_end;note\n2;3;ok');
  assert.match(run(0, 'other.csv', 'rules.json', 'semi.json'), /1 data row\./);
  await writeFile(file('schema-bad.json'), JSON.stringify({...rules,
    'x-moonfriction-rowRules': [{left: 'unknown', op: '<', right: 'i_end'}]}));
  assert.match(run(2, 'cycles.csv', 'schema-bad.json'), /row-rule-schema,file=schema-bad\.json/);
  await writeFile(file('v2.json'), JSON.stringify({...rules,
    $schema: 'https://datapackage.org/profiles/2.0/tableschema.json',
    uniqueKeys: [['i_start', 'i_end']]}));
  assert.match(run(2, 'cycles.csv', 'v2.json'), /unsupported,file=v2\.json.*version 2\.0/);
  await writeFile(file('tokens.json'), '{"delimiter":"::","lineTerminator":"<E>"}');
  await writeFile(file('tokens.csv'), 'i_start::i_end::note<E>2::3::"a\n<E>b"<E>4::4::bad<E>');
  assert.match(run(1, 'tokens.csv', 'rules.json', 'tokens.json'),
    /row-rule,file=tokens\.csv,line=2,endLine=2::.*data row 2/);
  await writeFile(file('bad-dialect.json'), '{"delimiter":""}');
  assert.match(run(2, 'cycles.csv', 'rules.json', 'bad-dialect.json'), /file=bad-dialect\.json/);
  await writeFile(file('bad-utf8.csv'), Buffer.from([0xc3]));
  assert.match(run(2, 'bad-utf8.csv'), /file=bad-utf8\.csv::.*UTF-8/);
  assert.match(run(2, ''), /Missing required input "csv"/);
  assert.match(run(2, 'absent.csv'), /absent\.csv.*ENOENT/);
  assert.match(run(2, '../outside.csv'), /inside the checkout/);
  if (process.platform !== 'win32') {
    await writeFile(path.join(dir, 'outside.csv'), broken);
    await symlink(path.join(dir, 'outside.csv'), file('link.csv'));
    assert.match(run(2, 'link.csv'), /symlink resolves outside/);
  }

  await writeFile(file('amount.json'), JSON.stringify({fields: [
    {name:'amount',type:'number',bareNumber:false,constraints:{minimum:0}},
  ]}));
  await writeFile(file('amount.csv'), 'amount\n95元\n−９５元\n');
  assert.match(run(1, 'amount.csv', 'amount.json'), /minimum,file=amount\.csv,line=3,endLine=3/);
  await writeFile(file('weeks.json'), JSON.stringify({fields: [
    {name:'week',type:'date',format:'%Y %W %w',constraints:{unique:true}},
    {name:'amount',type:'number',groupChar:',',constraints:{minimum:1234.5}},
  ]}));
  await writeFile(file('weeks.csv'), 'week,amount\n2024 53 3,"１,２３４.５０"\n2025 00 3,١٢٣٤\n');
  const weeks = run(1, 'weeks.csv', 'weeks.json');
  assert.match(weeks, /unique,file=weeks\.csv,line=3,endLine=3/);
  assert.match(weeks, /minimum,file=weeks\.csv,line=3,endLine=3/);
  assert.equal(weeks.split('\n').filter(line => line.startsWith('::error')).length, 2);
  const field = 'bad\n::warning::injected%';
  await writeFile(file('escaped.json'), JSON.stringify({fields: [{name: field, type:'integer'}]}));
  await writeFile(file('comma,percent%.csv'), '"' + field + '"\nnope');
  const escaped = run(1, 'comma,percent%.csv', 'escaped.json');
  assert.match(escaped, /file=comma%2Cpercent%25\.csv,line=3,endLine=3/);
  assert.match(escaped, /bad%0A::warning::injected%25/);
  assert.equal(escaped.split('\n').filter(line => line.startsWith('::')).length, 1);
  await writeFile(file('cycles.csv'), 'i_start,i_end,note\n' + '5,1,error\n'.repeat(25));
  const capped = run(1);
  assert.equal(capped.split('\n').filter(line => line.startsWith('::error')).length, 10);
  assert.match(capped, /25 validation errors.*Showing the first 10/);
  console.log('Action passed from a separate checkout with an empty PATH, including row-rule annotations and exit codes.');
} finally {
  await rm(dir, {recursive:true, force:true});
}
