// A local filesystem workload. Time fresh CLI processes including startup,
// SHA-256 and durable SQLite commits. Generating files is outside the timers.
import {strict as assert} from 'node:assert';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {mkdirSync, mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';

const cli = fileURLToPath(new URL('shard-integrity.mjs',import.meta.url));
const {values} = parseArgs({options:{
  shards:{type:'string',default:'1000'}, changes:{type:'string',default:'10'}, rounds:{type:'string',default:'1'}
}});
const n = Number(values.shards), k = Number(values.changes), rounds = Number(values.rounds);
assert(Number.isSafeInteger(rounds) && rounds > 0);
assert(Number.isSafeInteger(n) && n > 0 && n <= 2147483647);
assert(Number.isSafeInteger(k) && k > 0 && k <= n);
const result = {node:process.version,platform:process.platform,arch:process.arch,shards:n,changes:k,rounds,
  scope:'Synthetic 22-byte CSV files. Fresh Node CLI per sample, including startup. OS cache uncontrolled.',
  samplesMs:[],mediansMs:{},reports:{}};
for (let round = 0; round < rounds; round++) {
  const sample = {};
  const scratch = mkdtempSync(join(tmpdir(),'mfd1-bench-'));
  const base = join(scratch,'data'), db = join(scratch,'delivery.sqlite');
  const changes = join(scratch,'changes.json'), paths = join(scratch,'paths.json');
  const name = i => 'set-' + Math.floor(i/1000) + '/' + String(i).padStart(10,'0') + '.csv';
  const data = (i,value) => 'id,stock\n' + String(i).padStart(10,'0') + ',' + value + '\n';
  function run(label,action,store,...args) {
    const start = performance.now();
    const p = spawnSync(process.execPath,[cli,action,base,store,...args],{encoding:'utf8'});
    const ms = performance.now() - start;
    assert.equal(p.status,0,p.stderr || p.stdout);
    const report = JSON.parse(p.stdout);
    sample[label] = ms;
    if (round) assert.deepEqual(report,result.reports[label]);
    else result.reports[label] = report;
    return report;
  }
  try {
    mkdirSync(base);
    for (let i = 0; i < n; i++) {
      if (!(i % 1000)) mkdirSync(join(base,'set-' + Math.floor(i/1000)));
      writeFileSync(join(base,name(i)),data(i,1));
    }
    const initial = run('initial','build',db);
    const files = [];
    for (let j = 0; j < k; j++) {
      const i = Math.floor(n*j/k);
      const bytes = data(i,2);
      writeFileSync(join(base,name(i)),bytes);
      files.push([name(i),createHash('sha256').update(bytes).digest('hex')]);
    }
    writeFileSync(changes,JSON.stringify({base:initial.receipt,files}));
    writeFileSync(paths,JSON.stringify(files.map(item => item[0])));
    const update = run('update','update',db,'--trusted-changes',changes);
    assert.equal(update.changedFiles,k);
    assert.equal(update.checkedFiles,k);
    assert.notEqual(initial.root,update.root);
    const selected = run('selected','verify',db,'--expect',update.receipt,'--paths',paths);
    assert.equal(selected.checkedFiles,k);
    const full = run('full','verify',db,'--expect',update.receipt);
    assert.equal(full.checkedFiles,n);
    assert.equal(selected.root,full.root);
    const rebuilt = run('rebuilt','build',join(scratch,'fresh.sqlite'));
    assert.equal(rebuilt.root,full.root);
    result.samplesMs.push(sample);
  } finally { rmSync(scratch,{recursive:true,force:true}); }
}
for (const label of Object.keys(result.reports)) {
  const times = result.samplesMs.map(row => row[label]).sort((a,b) => a-b);
  result.mediansMs[label] = (times[Math.floor(rounds/2)] + times[Math.floor((rounds-1)/2)]) / 2;
}
console.log(JSON.stringify(result,null,2));
