import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {appendFile, mkdtemp, readFile, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {loadBundle, exportBundle, validateStream} from './cli.mjs';

const example = 'examples/annotated-csv';
const readJson = async file => JSON.parse(await readFile(file, 'utf8'));
const [dialect, schema, manifest] = await Promise.all(
  ['dialect','schema','datapackage'].map(name => readJson(path.join(example, name + '.json'))));
assert.deepEqual(manifest.resources[0].dialect, dialect);
assert.deepEqual(manifest.resources[0].schema, schema);

const dir = await mkdtemp(path.join(tmpdir(), 'moonfriction-parity-'));
const file = name => path.join(dir, name);
const rules = file('schema.json'), format = file('dialect.json'), csv = file('station.csv');
const descriptor = file('datapackage.json');
try {
  await writeFile(rules, JSON.stringify(schema));
  const resource = {name:'station',path:'station.csv',schema:'schema.json',dialect:'dialect.json'};
  await writeFile(descriptor, JSON.stringify({resources:[resource]}));
  const data = '# header comment\r\nID| NOTE\r\n1| "茶🙂\r\n# note"\r\n# tail\r\n';
  async function both(options, text, expected) {
    await writeFile(format,JSON.stringify(options));
    await writeFile(csv,text);
    const batch = (await loadBundle(descriptor)).report;
    assert.deepEqual(batch.errors.map(e => [e.code,e.row,e.field]),expected);
    for (const chunk of [1,2,7,65536]) {
      const stream = await validateStream(rules,csv,['--dialect',format],chunk);
      assert.equal(stream.ok,batch.ok);
      assert.deepEqual(stream.errors.map(e => [e.code,e.row,e.field]),expected);
      for (const [i,err] of stream.errors.entries()) assert.deepEqual(err.source,batch.errors[i].source);
      if (batch.ok) assert.equal(stream.rows,batch.resources[0].rows);
    }
  }
  await both(dialect,data,[]);
  await both({...dialect,escapeChar:' '},'id|note\n1| |word\n',[]);
  await both(dialect,data+'2| "unterminated\\nline',[['csv',2,'']]);
  await both(dialect,data+'2| "closed"x',[['csv',2,'']]);
  await both(dialect,data+'01| again',[['primary-key-duplicate',2,'id']]);
  await both({...dialect,caseSensitiveHeader:true},data,[['header',0,'']]);
  await both({...dialect,header:false,nullSequence:'NULL'},'# remark\n1| NULL',[['required',1,'note']]);
  await both({...dialect,header:false},'# only',[]);
  await both(dialect,await readFile(path.join(example,'observations.csv'),'utf8'),[]);

  const tokens = {...dialect, delimiter:'||', lineTerminator:'<E>', escapeChar:'!'};
  const wire = '\uFEFF# ignore "bad\r\ncomment<E>ID|| NOTE<E>1|| "茶🙂||a<E>\r\n#b""c"<E>';
  await both(tokens,wire + '2|| a!||b!<E>c<E>',[]);
  await both(tokens,wire + '01|| duplicate<E>',[['primary-key-duplicate',2,'id']]);
  await both(tokens,wire + '2|| "closed"<E',[['csv',2,'']]);
  await both(tokens,wire + '2|| open!',[['csv',2,'']]);
  await both(tokens,wire + '2|| "open\r\nnext\n',[['csv',2,'']]);
  await both(tokens,'# comment only\n',[['header',0,'']]);
  await both({...tokens,header:false,nullSequence:'NA'},'1|| NA<E>',[['required',1,'note']]);
  await both({...tokens,delimiter:'🍃🍃',lineTerminator:'終🙂'},'id🍃🍃note終🙂1🍃🍃x🍃',[]);
  await both({delimiter:'::'},'id::note\r\n1::"a\nb"\r2::y\n',[]);
  assert.equal((await validateStream(rules,csv,['--delimiter','::'],1)).rows,2);

  await writeFile(format,JSON.stringify(dialect));
  await writeFile(csv,data);
  await writeFile(file('second.csv'),'# log\rid|note\r# ignored\r01| "multi\rline"');
  resource.path=['station.csv','second.csv'];
  await writeFile(descriptor,JSON.stringify({resources:[resource]}));
  const [error] = (await loadBundle(descriptor)).report.errors;
  assert.deepEqual(error.source,{path:'second.csv',startLine:4,endLine:5});
  assert.deepEqual(error.firstOccurrence,{path:'station.csv',startLine:3,endLine:4});
  assert.equal(error.field,'id');
  await writeFile(file('second.csv'),'# before\nwrong|header');
  assert.deepEqual((await loadBundle(descriptor)).report.errors[0].source,
    {path:'second.csv',startLine:2,endLine:2});
  const periodResource = {name:'periods',path:'periods.csv',schema:{fields:[
    {name:'year',type:'year'},{name:'month',type:'yearmonth',constraints:{minimum:'2024-05Z'}}
  ]}};
  await writeFile(descriptor, JSON.stringify({resources:[periodResource]}));
  const periodData = 'year,month\r\n2024Z,2024-06+02:00\r\n';
  await writeFile(file('periods.csv'),periodData);
  const original = await loadBundle(descriptor);
  assert.equal(original.report.ok,true);
  await exportBundle(original,file('exported'));
  assert.equal(await readFile(file('exported/periods.csv'),'utf8'),periodData);
  assert.deepEqual((await loadBundle(file('exported/datapackage.json'))).report,original.report);

  const key = [{name:'id'}];
  await writeFile(descriptor, JSON.stringify({resources:[
    {name:'catalog',path:'catalog.csv',dialect:{escapeChar:'\\'},schema:{fields:key}},
    {name:'orders',path:'orders.csv',schema:{fields:key,foreignKeys:[
      {fields:'id',reference:{resource:'catalog',fields:'id'}},
    ]}},
  ]}));
  await writeFile(file('catalog.csv'), 'id\nfirst\\\n');
  await writeFile(file('orders.csv'), 'id\n"first\n"\n');
  function index(action, status, ...extra) {
    const command = spawnSync(process.execPath, ['scripts/cli.mjs','index',action,
      descriptor,file('keys.sqlite'),...extra], {encoding:'utf8'});
    assert.equal(command.status,status,command.stderr || command.stdout);
    return JSON.parse(command.stdout);
  }
  index('build',0,'catalog','id');
  index('validate',0);
  // An escaped LF at EOF leaves the previous key open to bytes appended later.
  await appendFile(file('catalog.csv'),'continued\n');
  assert.equal(index('update',0).stats.rebuiltShards,1);
  await writeFile(file('orders.csv'),'id\n"first\n"\n"first\ncontinued"\n');
  const updated = index('validate',1);
  assert.deepEqual(updated.errors.map(e => [e.code,e.row]),[['foreign-key',1]]);
  // After a terminating LF, the same dialect can use an incremental update.
  await appendFile(file('catalog.csv'),'another\n');
  assert.equal(index('update',0).stats.appendedShards,1);
  // A physical LF alone is data until the entire declared token matches.
  const tokenPackage = await readJson(descriptor);
  tokenPackage.resources[0].dialect = {lineTerminator:'<E>\n'};
  await writeFile(descriptor,JSON.stringify(tokenPackage));
  await writeFile(file('catalog.csv'),'id<E>\nfirst\n');
  await writeFile(file('orders.csv'),'id\n"first\n"\n');
  await rm(file('keys.sqlite'));
  index('build',0,'catalog','id');
  index('validate',0);
  await appendFile(file('catalog.csv'),'continued<E>\n');
  assert.equal(index('update',0).stats.rebuiltShards,1);
  assert.deepEqual(index('validate',1).errors.map(e => e.code),['foreign-key']);
  await appendFile(file('catalog.csv'),'another<E>\n');
  assert.equal(index('update',0).stats.appendedShards,1);
  await writeFile(file('orders.csv'),'id\n"first\ncontinued"\nanother\n');
  index('validate',0);
  console.log('CSV batch/stream parity and physical source locations passed');
} finally {
  await rm(dir,{recursive:true,force:true});
}
