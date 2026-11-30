import assert from 'node:assert/strict';
import {spawn, spawnSync} from 'node:child_process';
import {once} from 'node:events';
import {appendFileSync, cpSync, mkdtempSync, mkdirSync,
  readdirSync, rmSync, symlinkSync, writeFileSync} from 'node:fs';
import {join, resolve} from 'node:path';
import {tmpdir} from 'node:os';
import {setTimeout as delay} from 'node:timers/promises';
import {SpillStore} from './spill.mjs';

const root = mkdtempSync(join(tmpdir(), 'moonfriction-spill-test-'));
const temp = join(root,'temp');
mkdirSync(temp);
const manifest = join(root,'datapackage.json');
const cli = resolve('scripts/cli.mjs');
const text = (file, body) => writeFileSync(join(root,file),body);
const run = (p = manifest, args = [], nodeArgs = []) => spawnSync(process.execPath,
  [...nodeArgs, cli, 'validate-external', p, '--temp-dir', temp, ...args], {encoding:'utf8'});
function report(code, path, args) {
  const result = run(path,args);
  assert.equal(result.status,code,result.stderr || result.stdout);
  assert.deepEqual(readdirSync(temp),[]);
  return JSON.parse(result.stdout);
}
try {
  const fields = [{name:'sku',type:'integer'},{name:'region'},{name:'note'}];
  const pair = ['sku','region'];
  const resources = [
    {name:'sales',path:['day1.csv','day2.csv'],schema:{fields,
      foreignKeys:[{fields:pair,reference:{resource:'catalog',fields:pair}}]}},
    {name:'catalog',path:'catalog.csv',schema:{fields,primaryKey:pair}}
  ];
  const save = () => text('datapackage.json', JSON.stringify({resources}));
  save();
  text('catalog.csv','sku,region,note\n9007199254740993,北京,hello\n');
  text('day1.csv','sku,region,note\n09007199254740993,北京,ok\n');
  text('day2.csv','sku,region,note\r\n9007199254740992,北京,"two\r\nlines"\r\n,北京,skip\r\n');
  let result = report(1);
  assert.equal(result.error_count,1);
  assert.deepEqual(result.errors[0].source,{path:'day2.csv',startLine:2,endLine:3});
  assert.equal(result.errors[0].row,2);
  assert.deepEqual(report(1,manifest,['--max-errors','0']).errors,[]);
  appendFileSync(join(root,'catalog.csv'),'09007199254740993,北京,duplicate\n');
  result = report(1);
  const duplicate = result.errors.find(e=>e.code==='primary-key-duplicate');
  assert.deepEqual(duplicate.firstOccurrence,{path:'catalog.csv',startLine:2,endLine:2});
  assert.equal(result.error_count,2);
  resources[1].schema.fields = [{...fields[0],constraints:{unique:true}},...fields.slice(1)];
  save();
  result = report(1);
  assert.deepEqual(result.errors.map(e=>e.code),['unique']);
  text('day2.csv','sku,region,note\n42,京,"unfinished');
  assert.equal(report(1).complete,false);
  text('day2.csv','sku,region,note\n42,京,' + 'x'.repeat(270000));
  assert.match(report(1,manifest,['--memory-mib','1']).errors[0].message,/sort buffer/);
  text('day2.csv','sku,region,note\n');
  resources[1].hash = 'md5:00000000000000000000000000000000';
  save();
  assert.match(run().stderr,/checksum/);
  delete resources[1].hash;
  symlinkSync(cli,join(root,'outside.csv'));
  resources[1].path = 'outside.csv';
  save();
  assert.match(run().stderr,/escapes/);
  resources[1].path = 'catalog.csv';
  save();

  // Corrupt an already-closed run, then verify a digest failure reaches the caller.
  const store = new SpillStore(temp,1048576);
  try {
    store.add('a\t0'); store.flush();
    appendFileSync(join(store.dir,readdirSync(store.dir)[0]),'extra\t0\n');
    assert.throws(()=>store.finish(()=>{}),/damaged/);
  } finally { store.close(); }

  // Inject an actual failed write at the file adapter boundary in a fresh CLI.
  text('full.cjs', "const fs=require('node:fs');fs.writeSync=()=>{throw Object.assign(Error('ENOSPC simulated'),{code:'ENOSPC'})};require('node:module').syncBuiltinESMExports();");
  const full = run(manifest,[],['--require',join(root,'full.cjs')]);
  assert.equal(full.status,2);
  assert.match(full.stderr,/ENOSPC/);
  assert.deepEqual(readdirSync(temp),[]);

  const iana = join(root,'iana');
  cpSync('examples/iana-tzdb',iana,{recursive:true});
  const real = join(iana,'relations.json');
  assert.equal(report(0,real).resources[2].rows,423);
  appendFileSync(join(iana,'memberships.csv'),'Europe/Zurich,ZZ\n');
  assert.deepEqual(report(1,real).errors[0].source,{path:'memberships.csv',startLine:425,endLine:425});

  // Interrupt only this test process after it has created its private spill directory.
  const header = 'sku,region,note\n';
  text('day2.csv', header + '42,NY,sample\n'.repeat(500000));
  const child = spawn(process.execPath,[cli,'validate-external',manifest,'--temp-dir',temp,'--memory-mib','1'],
    {stdio:'ignore'});
  const closed = once(child,'close');
  try {
    for (let i=0;i<500 && !readdirSync(temp).length && child.exitCode===null;i++) await delay(10);
    assert.equal(readdirSync(temp).length,1);
    child.kill('SIGTERM');
    const [code] = await closed;
    assert.equal(code,143);
    assert.deepEqual(readdirSync(temp),[]);
  } finally { if (child.exitCode === null && !child.signalCode) child.kill('SIGKILL'); }
  console.log('External package validation: shards, exact keys, locations, constraints, limits, IANA and spill failures passed');
} finally { rmSync(root,{recursive:true,force:true}); }
