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
function run(status, csv = 'cycles.csv', schema = 'rules.json', dialect = '', extra = {}) {
  const result = spawnSync(process.execPath, [action], {
    cwd: dir, encoding: 'utf8',
    env: {...process.env, PATH: '', GITHUB_WORKSPACE: workspace,
      INPUT_CSV: csv, INPUT_SCHEMA: schema, INPUT_DIALECT: dialect, INPUT_BASELINE:'', 'INPUT_FAIL-ON':'any',
      GITHUB_OUTPUT:'', GITHUB_STEP_SUMMARY:'', RUNNER_TEMP:'', ...extra},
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
  // GitHub runner files are outside the checkout. Never reuse those of the
  // job running this harness, including for the intentionally failing cases.
  const outputs = path.join(dir,'action-output');
  const summary = path.join(dir,'action-summary');
  const env = {RUNNER_TEMP:dir,GITHUB_OUTPUT:outputs,GITHUB_STEP_SUMMARY:summary,
    INPUT_BASELINE:'baseline.csv','INPUT_FAIL-ON':'new'};
  const compare = (status, extra={}) => run(status,'cycles.csv','rules.json','',{...env,...extra});
  const load = async () => {
    const vars = Object.fromEntries((await readFile(outputs,'utf8')).trimEnd().split('\n')
      .map(line => [line.slice(0,line.indexOf('=')),line.slice(line.indexOf('=')+1)]));
    assert.ok(vars.report.startsWith(dir + path.sep));
    const raw = await readFile(vars.report,'utf8');
    assert.doesNotMatch(raw, /PRIVATE|::error::/);
    return [vars, JSON.parse(raw)];
  };
  const header = 'i_start,i_end,note\r\n';
  const recurring = '5,3,"PRIVATE\n::error::do-not-emit"\r\n';
  const valid = '1,2,ok\r\n';
  await writeFile(file('baseline.csv'),header + recurring + recurring + '2,1,no\r\n');
  await writeFile(file('cycles.csv'),header + valid + recurring + '3,2,changed\r\n');
  const compared = compare(1);
  assert.match(compared,/::warning .*file=cycles\.csv,line=3,endLine=4::/);
  assert.match(compared,/::error .*file=cycles\.csv,line=5,endLine=5::/);
  assert.doesNotMatch(compared,/PRIVATE|::error::do-not-emit/);
  const [v, report] = await load();
  assert.deepEqual([v.errors,v.introduced,v.persistent,v.absent], ['2','1','1','2']);
  assert.deepEqual(report.absent.map(d => d.source.startLine),[4,6]);
  assert.deepEqual(report.introduced.map(d=>d.row),[3]);
  assert.equal(report.ok,false);
  assert.match(await readFile(summary,'utf8'),/introduced=1.*persistent=1.*absent=2/);
  await writeFile(file('cycles.csv'),header + recurring + valid);
  assert.match(compare(0),/Introduced 0, persistent 1, no longer observed 2/);
  assert.equal((await load())[1].ok,true);
  assert.match(compare(1,{'INPUT_FAIL-ON':'any'}),/::error .*Existing/);
  assert.equal((await load())[1].ok,false);
  await writeFile(file('cycles.csv'),header + recurring.repeat(3));
  assert.match(compare(1),/Introduced 1, persistent 2, no longer observed 1/);
  await writeFile(file('cycles.csv'),header + valid);
  assert.match(compare(0),/Introduced 0, persistent 0, no longer observed 3/);
  const beforeFailure = await readFile(outputs,'utf8');
  assert.match(compare(2,{INPUT_BASELINE:''}),/new with a baseline/);
  assert.match(compare(2,{'INPUT_FAIL-ON':'never'}),/Expected fail-on/);
  assert.match(compare(2,{INPUT_BASELINE:'./cycles.csv'}),/different files/);
  assert.match(compare(2,{INPUT_BASELINE:'../bad.csv'}),/inside the checkout/);
  await writeFile(file('baseline.csv'),header + '1,3,"broken');
  assert.match(compare(2),/file=baseline\.csv.*Unterminated/);
  await writeFile(file('baseline.csv'),header + '4,2,oops\n'.repeat(10001));
  assert.match(compare(2),/Maximum 10000/);
  await writeFile(file('baseline.csv'),header + valid);
  await writeFile(file('cycles.csv'),header + '9,1,"bad\n');
  assert.match(compare(2),/file=cycles\.csv.*Unterminated/);
  assert.equal(await readFile(outputs,'utf8'),beforeFailure);
  // A field failure in the baseline must not conceal new primary-key
  // failures in otherwise valid records, including composite typed aliases.
  const primary = {fields:[{name:'id',type:'integer'}, {name:'n',type:'integer',constraints:{minimum:1}}, {name:'label'}],primaryKey:['id','label']};
  await writeFile(file('rules.json'), JSON.stringify(primary));
  const first = 'id,n,label\n1,1,a\n';
  const legacy = '2,0,"bad\nvalue"\n';
  const dup = '001,1,a\n';
  const bad = 'bad,1,a\n';
  const base = first + legacy;
  await writeFile(file('baseline.csv'), base);
  await writeFile(file('cycles.csv'), base + dup + ',1,a\n' + bad);
  assert.match(compare(1), /Introduced 3, persistent 1, no longer observed 0/);
  const keyDelta = (await load())[1];
  assert.deepEqual(keyDelta.introduced.map(d=>[d.code,d.source.startLine]),
    [['primary-key-duplicate',5],['primary-key-null',6],['type',7]]);
  await writeFile(file('baseline.csv'), base + dup);
  await writeFile(file('cycles.csv'), first + dup);
  assert.match(compare(0),/Introduced 0, persistent 1, no longer observed 1/);
  await writeFile(file('cycles.csv'), base + dup.repeat(10002));
  assert.match(compare(2),/Maximum 10000/);
  await writeFile(file('cycles.csv'), 'id,n,label\n' + ('1,0,' + 'a'.repeat(900000) + '\n').repeat(5));
  assert.match(compare(2),/file=cycles\.csv,line=6,endLine=6::.*data row 5.*retained record budget/);
  // A legacy width error must not hide newly repeated keys. Compare only
  // present columns, and never evaluate row rules on malformed records.
  const ragged = {
    fields: [{name:'u',type:'integer',constraints:{unique:true}}, {name:'id',type:'integer'},
      {name:'tenant'}, {name:'lo',type:'integer'}, {name:'hi',type:'integer'}, {name:'note'}],
    primaryKey:['tenant','id'],
    'x-moonfriction-rowRules': [{left:'lo',op:'<',right:'hi'}],
  };
  const headings = 'u,id,tenant,lo,hi,note\n';
  const uneven = headings + '11,1,A,4,1\n12,2,B,4,1,ok,extra\n';
  await writeFile(file('rules.json'), JSON.stringify(ragged));
  await writeFile(file('baseline.csv'), uneven);
  await writeFile(file('cycles.csv'), uneven + '011,01,A,1,2,ok\n012,02,B,1,2,ok\n');
  assert.match(run(1), /2 validation errors/);
  assert.match(compare(1), /Introduced 4, persistent 2, no longer observed 0/);
  const unevenDelta = (await load())[1];
  assert.deepEqual(unevenDelta.persistent.map(d=>d.code), ['row-width','row-width']);
  assert.deepEqual(unevenDelta.introduced.map(d=>[d.row,d.code]), [
    [3,'unique'], [3,'primary-key-duplicate'], [4,'unique'], [4,'primary-key-duplicate'],
  ]);
  const seed = headings + '11,1,A,1,2,ok\n';
  await writeFile(file('baseline.csv'), seed);
  await writeFile(file('cycles.csv'), seed + '011,1\n13,1,\n011,X,A\n011,1,A\n');
  compare(1);
  assert.deepEqual((await load())[1].introduced.map(d=>[d.row,d.code]), [
    [2,'row-width'], [2,'unique'],
    [3,'row-width'], [3,'primary-key-null'],
    [4,'row-width'], [4,'unique'], [4,'type'],
    [5,'row-width'], [5,'unique'], [5,'primary-key-duplicate'],
  ]);
  await writeFile(file('rules.json'), '{"fields":[{"name":"id","constraints":{"minimum":1,"minim\\u0075m":0}}]}');
  assert.match(compare(2),/Invalid JSON table schema/);
  await writeFile(file('rules.json'),JSON.stringify(primary));
  await writeFile(file('dupe.json'),'{"delimiter":";","delimiter":","}');
  assert.match(compare(2,{INPUT_DIALECT:'dupe.json'}),/dialect/);
  console.log('Action passed from a separate checkout with an empty PATH, including row-rule annotations and exit codes.');
} finally {
  await rm(dir, {recursive:true, force:true});
}
