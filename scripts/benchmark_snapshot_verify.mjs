// MFS1 compatibility check. With --baseline, time full verify() in fresh workers
// against identical SQLite bytes. Synthetic metadata, not a CSV throughput test.
import {strict as assert} from 'node:assert';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {mkdtempSync, rmSync} from 'node:fs';
import {platform, arch, tmpdir} from 'node:os';
import {resolve, join} from 'node:path';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
import {SnapshotStore} from './snapshot-store.mjs';

const script = fileURLToPath(import.meta.url);
const sha = text => createHash('sha256').update(text).digest('hex');
const summary = {ok:true, revision:1, target:'目录', fields:['键']};

function seed(file, count) {
  const store = new SnapshotStore(file, true);
  const db = store.db;
  try {
    db.exec('BEGIN');
    const insert = db.prepare('INSERT INTO shards VALUES(?,?,?,?,?,?)');
    const key = db.prepare('INSERT INTO keys VALUES(?,?,?)');
    const paths = [];
    // Reverse insertion and variable-width indices exercise SQLite's path order.
    for (let i = count; i > 0; i--) {
      const path = '京🌧/路径-"\\\n-' + i + '.csv';
      const k = '编号' + (i % 37);
      const n = i % 3;
      paths.push(path);
      insert.run(path, sha(path), 512 + i, n, 1, n ? sha(JSON.stringify([k,n])) : '0'.repeat(64));
      if (n) key.run(path, k, n);
    }
    store.save({revision:1, target:summary.target, fields:summary.fields, paths});
    db.exec('COMMIT');
    const {body, digest} = db.prepare('SELECT * FROM state').get();
    // Preserve the original MFS1 specification as an independent, non-streaming
    // oracle outside the timed workers, including empty and singleton lists.
    const tuples = db.prepare('SELECT * FROM shards ORDER BY path').all().map(
      s => [s.path,s.hash,s.size,s.rows,s.lf,s.keyDigest]);
    assert.equal(digest, sha(JSON.stringify([body, tuples])));
    return digest;
  } finally { db.close(); }
}

function corruption(file) {
  const store = new SnapshotStore(file);
  try {
    for (const [sql, error] of [
      ["UPDATE state SET body=body||' '", /metadata checksum/],
      ["UPDATE shards SET size=size+1 WHERE path=(SELECT max(path) FROM shards)", /metadata checksum/],
      ["UPDATE keys SET n=n+1 WHERE path=(SELECT max(path) FROM keys)", /key checksum/],
    ]) {
      store.db.exec('BEGIN;' + sql);
      assert.throws(() => store.verify(), error);
      store.db.exec('ROLLBACK');
    }
    assert.deepEqual(store.verify(), summary);
  } finally { store.db.close(); }
}

function measure(module, file) {
  const p = spawnSync(process.execPath, [script, '--worker', module, file], {encoding:'utf8'});
  assert.equal(p.status, 0, p.stderr);
  return JSON.parse(p.stdout);
}

function median(rows, key) {
  const values = rows.map(row => row[key]).sort((a,b) => a-b);
  const mid = Math.floor(values.length / 2);
  return (values[mid] + values[values.length - mid - 1]) / 2;
}

if (process.argv[2] === '--worker') {
  const {SnapshotStore: Store} = await import(pathToFileURL(process.argv[3]));
  const store = new Store(process.argv[4]);
  try {
    store.db.exec('BEGIN');
    const start = performance.now();
    const result = store.verify();
    const ms = performance.now() - start;
    assert.deepEqual(result, summary);
    console.log(JSON.stringify({ms, peakMiB:process.resourceUsage().maxRSS/1024}));
  } finally { store.db.close(); }
} else {
  const {values} = parseArgs({options:{
    baseline:{type:'string'}, shards:{type:'string', default:'1024'}, rounds:{type:'string', default:'1'},
  }});
  const count = Number(values.shards), rounds = Number(values.rounds);
  assert(Number.isSafeInteger(count) && count > 1 && Number.isSafeInteger(rounds) && rounds > 0);
  const modules = {current:fileURLToPath(new URL('./snapshot-store.mjs', import.meta.url))};
  if (values.baseline) modules.baseline = resolve(values.baseline, 'scripts/snapshot-store.mjs');
  const folder = mkdtempSync(join(tmpdir(),'mfs1-'));
  try {
    const results = {node:process.version, platform:platform(), arch:arch(), shards:count, rounds,
      scope:'synthetic MFS1 metadata and zero or one key per shard, full SnapshotStore.verify()',
      samples:{}, medians:{}};
    for (const size of [0, 1, count]) {
      const file = join(folder, size + '.sqlite');
      const digest = seed(file, size);
      if (size !== count) {
        for (const module of Object.values(modules)) measure(module, file);
        continue;
      }
      results.digest = digest;
      for (let i = 0; i < rounds; i++) {
        const order = Object.keys(modules);
        if (i % 2 === 0) order.reverse();
        for (const name of order) (results.samples[name] ??= []).push(measure(modules[name], file));
      }
      for (const [name, rows] of Object.entries(results.samples)) {
        results.medians[name] = {ms:median(rows,'ms'), peakMiB:median(rows,'peakMiB')};
      }
      corruption(file);
    }
    console.log(JSON.stringify(results,null,2));
  } finally { rmSync(folder, {recursive:true, force:true}); }
}
