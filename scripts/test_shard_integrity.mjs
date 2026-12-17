// Independent MFD1 implementation, filesystem changes and real subprocess faults.
import {strict as assert} from 'node:assert';
import {spawn,spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {copyFileSync,existsSync,mkdirSync,mkdtempSync,renameSync,rmSync,truncateSync,writeFileSync,symlinkSync,utimesSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {DatabaseSync} from 'node:sqlite';
import {fileURLToPath} from 'node:url';

const cli = fileURLToPath(new URL('shard-integrity.mjs',import.meta.url));
const base = mkdtempSync(join(tmpdir(),'mfd1-test-'));
const dir = join(base,'delivery'), db = join(base,'tree.sqlite');
const sha = value => createHash('sha256').update(value).digest('hex');
function oracle(files,revision) {
  const sorted = [...files.keys()].sort((a,b) => Buffer.compare(Buffer.from(a),Buffer.from(b)));
  let hashes = sorted.map(name => sha('mfd1/leaf/' + sha(files.get(name)) + '/' + name));
  let level = 0;
  do {
    level++;
    const parents = [];
    for (let i = 0; i < hashes.length; i+=16) {
      parents.push(sha('mfd1/node/' + level + '/' + i/16 + '/' + hashes.slice(i,i+16).join('')));
    }
    hashes = parents;
  } while (hashes.length !== 1);
  const root = hashes[0];
  return {root,receipt:sha('mfd1/receipt/' + files.size + '/' + revision + '/' + root)};
}
function run(code,...args) {
  const p = spawnSync(process.execPath,[cli,...args],{encoding:'utf8',timeout:15000});
  assert.equal(p.status,code,JSON.stringify([args,p.stdout,p.stderr]));
  const message = (code === 2 ? p.stderr : p.stdout).split('\n').find(s => s.startsWith('{'));
  const result = JSON.parse(message);
  assert.equal(result.ok,code === 0);
  return result;
}
function writeJson(name,data) {
  const file = join(base,name+'.json');
  writeFileSync(file,JSON.stringify(data));
  return file;
}
function race(args) {
  return new Promise((resolve,reject) => {
    const p = spawn(process.execPath,[cli,...args]);
    let out = '', err = '';
    p.on('error',reject);
    p.stdout.on('data',b => out += b);
    p.stderr.on('data',b => err += b);
    p.on('close',code => resolve({code,out,err}));
  });
}

function checkPathsAndMetadata() {
  const data = join(base,'case-files'), tree = join(base,'case.sqlite');
  const folder = join(data,'Catalog'), files = ['Catalog/Blue.csv','Catalog/Green.csv','file\uFFFD.csv'];
  mkdirSync(folder,{recursive:true});
  if (process.platform !== 'win32') files.push('Catalog/events:2024.csv');
  for (const name of files) writeFileSync(join(data,name),'A');
  const {receipt} = run(0,'build',data,tree);
  const expect = ['--expect',receipt];
  const paths = ['--paths',writeJson('subset',files)];
  const verify = (code,...extra) => run(code,'verify',data,tree,...expect,...extra);
  const update = ['update',data,tree,'--trusted-changes',
    writeJson('approved',{base:receipt,files:[[files[0],sha('A')]]})];
  const proof = name => ['prove',data,tree,...expect,'--path',name];
  const detached = name => writeJson('detached-' + sha(name),run(0,...proof(name)));
  const blue = join(data,files[0]), original = detached(files[0]);
  verify(0,...paths);
  // Reading several files from the same directory must not scan it per file.
  const guard = `import fs from 'node:fs';
    import {syncBuiltinESMExports} from 'node:module';
    const readdir = fs.readdirSync, seen = new Set();
    fs.readdirSync = function(dir,...args) {
      if (seen.has(dir)) throw Error('Repeated directory scan: ' + dir);
      seen.add(dir);
      return readdir(dir,...args);
    };
    syncBuiltinESMExports();`;
  const cached = spawnSync(process.execPath,['--import','data:text/javascript,'+encodeURIComponent(guard),
    cli,'verify',data,tree,...expect,...paths],{encoding:'utf8'});
  assert.equal(cached.status,0,cached.stderr);
  // Renames differ even where both spellings can open the same file.
  // Rename through a temporary directory entry to force a real case change.
  for (const [from,to] of [[blue,join(folder,'blue.csv')],[folder,join(data,'catalog')]]) {
    const temp = join(data,'renamed');
    renameSync(from,temp);
    renameSync(temp,to);
    verify(2,...paths);
    run(2,...proof(files[0]));
    run(2,...update);
    verify(1);
    renameSync(to,temp);
    renameSync(temp,from);
    verify(0,...paths);
  }
  if (process.platform !== 'win32') {
    const colon = 'Catalog/events:2024.csv';
    run(0,'check-proof',join(data,colon),detached(colon),...expect,'--path',colon);
    // POSIX resolves '..' against the symlink target. Do not use join() to
    // construct the inputs below because it removes the traversal.
    const link = join(base,'catalog-alias');
    symlinkSync(folder,link);
    const parent = link + '/..';
    writeFileSync(join(base,'flat.csv'),'A');
    writeFileSync(join(data,'flat.csv'),'B');
    run(2,'check-proof',parent+'/flat.csv',original,...expect,'--path',files[0]);
    writeFileSync(join(data,'flat.csv'),'A');
    run(0,'check-proof',parent+'/flat.csv',original,...expect,'--path',files[0]);
    rmSync(join(data,'flat.csv'));
    run(2,'build',data,parent+'/inside.sqlite');
    assert.equal(existsSync(join(data,'inside.sqlite')),false);
    run(0,'verify',parent,tree,...expect);
    const fifo = join(base,'changes.pipe');
    assert.equal(spawnSync('mkfifo',[fifo]).status,0);
    verify(2,'--paths',fifo);
    run(2,'update',data,tree,'--trusted-changes',fifo);
    run(2,'check-proof',blue,fifo,...expect,'--path',files[0]);
  }
  const oversize = writeJson('large',[]);
  truncateSync(oversize,65537);
  assert.match(run(2,'check-proof',blue,oversize,...expect,'--path',files[0]).error,/65536/);
  truncateSync(oversize,16*1024*1024+1);
  assert.match(verify(2,'--paths',oversize).error,/16777216/);
  assert.match(run(2,'update',data,tree,'--trusted-changes',oversize).error,/16777216/);
  verify(0);
  // A real replacement character in a filename must not mask invalid
  // UTF-8 bytes inside a damaged SQLite TEXT value.
  const store = new DatabaseSync(tree);
  try {
    const damaged = store.prepare("UPDATE files SET path=CAST(x'66696c65802e637376' AS TEXT) WHERE path=?");
    assert.equal(damaged.run('file\uFFFD.csv').changes,1);
  } finally { store.close(); }
  assert.match(verify(2).error,/UTF-8/);
  assert.match(run(2,...proof(files[0])).error,/UTF-8/);
}

try {
  checkPathsAndMetadata();
  mkdirSync(dir);
  run(2,'build',dir,db); // empty
  const files = new Map();
  const put = (name,data) => {
    files.set(name,data);
    writeFileSync(join(dir,name),data);
    utimesSync(join(dir,name),1600000000,1600000000);
  };
  const first = '000.csv', other = '001.csv', last = '📦.csv';
  put(first,'A');
  const single = run(0,'build',dir,join(base,'single.sqlite'));
  assert.equal(single.receipt,oracle(files,1).receipt);
  mkdirSync(join(dir,'样本'));
  for (let i = 1; i < 255; i++) put(String(i).padStart(3,'0')+'.csv','A');
  put('样本/上海.csv',Buffer.alloc(262145,255));
  put(last,'B');
  run(2,'build',dir,join(dir,'invalid.sqlite'));
  const initial = run(0,'build',dir,db);
  assert.equal(initial.receipt,oracle(files,1).receipt);
  assert.equal(initial.count,257);
  run(2,'build',dir,db);
  const verify = (status,receipt,...args) => run(status,'verify',dir,db,'--expect',receipt,...args);
  run(2,'verify',dir,db);
  verify(2,sha('fake'));
  verify(2,initial.receipt,'--expect',initial.receipt);
  assert.equal(verify(0,initial.receipt).checkedFiles,257);
  for (const paths of [[],null,[first,first],['../x'],['./'+first],['missing.csv']]) {
    verify(2,initial.receipt,'--paths',writeJson('bad',paths));
  }

  // Both a full and a singleton tail group. Check a file against the
  // independently supplied receipt and logical path, without the database.
  for (const name of [first,'016.csv','样本/上海.csv',last]) {
    const report = run(0,'prove',dir,db,'--expect',initial.receipt,'--path',name);
    assert.equal(report.proof.siblings.length,3);
    const check = (status,item,logical=name,expected=initial.receipt) =>
      run(status,'check-proof',join(dir,name),writeJson('proof',item),'--path',logical,'--expect',expected);
    check(0,report);
    check(2,report,'renamed.csv');
    check(2,report,name,sha('forged'));
    writeFileSync(join(dir,name),'corrupt');
    check(2,report);
    put(name,files.get(name));
    const changed = proof => ({proof:{...report.proof,...proof}});
    check(2,changed({revision:2}));
    check(2,changed({count:258}));
    check(2,changed({index:report.proof.index+1}));
    check(2,changed({siblings:report.proof.siblings.slice(1)}));
    check(2,changed({siblings:[...report.proof.siblings,[]]}));
    report.proof.siblings.at(-1)[0] = sha('forged');
    check(2,report);
  }

  // Same length and timestamps. The second file is intentionally omitted.
  put(first,'C');
  put(other,'D');
  const paths = ['--paths',writeJson('paths',[first])];
  assert.deepEqual(verify(1,initial.receipt,...paths).mismatches,[{path:first,reason:'checksum'}]);
  const change = (base,files) => ['update',dir,db,'--trusted-changes',writeJson('changes',{base,files})];
  const approval = [first,sha('C')];
  const ambiguous = join(base,'ambiguous.json');
  writeFileSync(ambiguous, '{"files":[],"f\\u0069les":' + JSON.stringify([approval]) +
    ',"base":"' + initial.receipt + '"}');
  assert.match(run(2,'update',dir,db,'--trusted-changes',ambiguous).error,/Duplicate JSON member/);
  writeFileSync(ambiguous, '["\\ud800"]');
  assert.match(verify(2,initial.receipt,'--paths',ambiguous).error,/surrogate/);
  writeFileSync(ambiguous, '['.repeat(65) + ']'.repeat(65));
  assert.match(verify(2,initial.receipt,'--paths',ambiguous).error,/nesting/);
  run(2,...change(initial.receipt,[]));
  run(2,...change(initial.receipt,[approval,approval]));
  run(2,...change(initial.receipt,[approval,[other,sha('wrong')]]));
  assert.equal(verify(1,initial.receipt).errors,2); // prior file write rolled back

  // Terminate the actual CLI at COMMIT. No injection hook in the product.
  const args = change(initial.receipt,[approval]);
  const mutate = `import {DatabaseSync} from 'node:sqlite';
    import {writeFileSync} from 'node:fs';
    const prepare = DatabaseSync.prototype.prepare;
    DatabaseSync.prototype.prepare = function(sql) {
      if (sql.startsWith('INSERT OR REPLACE INTO head')) {
        writeFileSync(${JSON.stringify(join(dir,first))},'changed while hashing');
      }
      return prepare.call(this,sql);
    };`;
  const interrupted = spawnSync(process.execPath,['--import','data:text/javascript,'+encodeURIComponent(mutate),cli,...args]);
  assert.equal(interrupted.status,2);
  assert.match(interrupted.stderr.toString(),/Input changed during operation/);
  put(first,'C');
  assert.equal(verify(1,initial.receipt).errors,2);
  const crash = `import {DatabaseSync} from 'node:sqlite';
    const exec = DatabaseSync.prototype.exec;
    DatabaseSync.prototype.exec = function(sql) {
      if (sql === 'COMMIT') process.kill(process.pid,'SIGKILL');
      return exec.call(this,sql);
    };`;
  const killed = spawnSync(process.execPath,['--import','data:text/javascript,'+encodeURIComponent(crash),cli,...args]);
  if (process.platform === 'win32') assert.notEqual(killed.status,0);
  else assert.equal(killed.signal,'SIGKILL');
  assert.equal(verify(1,initial.receipt).errors,2);

  const raceResults = await Promise.all([race(args),race(args)]);
  assert.deepEqual(raceResults.map(r => r.code).sort(),[0,2]);
  assert.match(raceResults.find(r => r.code===2).err,/Receipt mismatch/);
  const updated = JSON.parse(raceResults.find(r => !r.code).out);
  assert.equal(updated.revision,2);
  assert.equal(updated.changedFiles,1);
  assert.equal(updated.coverage,'selected');
  assert.equal(updated.checkedFiles,1);
  verify(2,initial.receipt);
  const local = verify(0,updated.receipt,...paths);
  assert.equal(local.coverage,'selected');
  assert.equal(local.checkedFiles,1);
  assert.deepEqual(verify(1,updated.receipt).mismatches,[{path:other,reason:'checksum'}]);
  const repaired = run(0,...change(updated.receipt,[[other,sha('D')]]));
  assert.equal(repaired.receipt,oracle(files,3).receipt);
  assert.equal(run(0,...change(repaired.receipt,[approval])).receipt,repaired.receipt);
  const fresh = run(0,'build',dir,join(base,'fresh.sqlite'));
  assert.equal(fresh.root,repaired.root);
  assert.notEqual(fresh.receipt,repaired.receipt);
  verify(0,repaired.receipt);
  writeFileSync(join(dir,'extra.csv'),'X');
  rmSync(join(dir,last));
  assert.deepEqual(verify(1,repaired.receipt).mismatches,[
    {path:last,reason:'missing'}, {path:'extra.csv',reason:'unexpected'}
  ]);
  put(last,'B');
  rmSync(join(dir,'extra.csv'));
  if (process.platform !== 'win32') {
    rmSync(join(dir,last));
    symlinkSync(db,join(dir,last));
    verify(2,repaired.receipt);
    verify(2,repaired.receipt,'--paths',writeJson('link',[last]));
    rmSync(join(dir,last));
    put(last,'B');
  }

  for (const [sql,selectedCode] of [
    ['UPDATE head SET revision=4',2],
    ['CREATE TRIGGER unexpected AFTER UPDATE ON files BEGIN DELETE FROM nodes; END',2],
    ["UPDATE files SET hash=replace(hex(zeroblob(32)),'0','1') WHERE slot=0",2],
    ["UPDATE nodes SET hash=hex(zeroblob(32)) WHERE level=2 AND slot=1",2],
    ['DELETE FROM nodes WHERE level=1 AND slot=0',2],
    // Hidden under an unaffected subtree. Only a full audit must detect it.
    ["UPDATE files SET hash=hex(zeroblob(32)) WHERE slot=256",0],
    ["INSERT INTO nodes VALUES(9,1,hex(zeroblob(32)))",0],
  ]) {
    const damaged = join(base,'damaged.sqlite');
    copyFileSync(db,damaged);
    const conn = new DatabaseSync(damaged);
    try { conn.exec(sql); } finally { conn.close(); }
    run(selectedCode,'verify',dir,damaged,'--expect',repaired.receipt,...paths);
    run(2,'verify',dir,damaged,'--expect',repaired.receipt);
  }
  console.log('MFD1 oracle, proofs, sparse updates, omissions, damaged nodes, SIGKILL and writer race passed.');
} finally { rmSync(base,{recursive:true,force:true}); }
