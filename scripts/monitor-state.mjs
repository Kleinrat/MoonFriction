// A checkpoint is an immutable SQLite image plus one small transactional
// pointer. Only a private successor is ever modified. The OS releases the
// SQLite writer lock on interruption; no stale PID or timeout-based takeover.
import {createHash, randomUUID} from 'node:crypto';
import {constants} from 'node:fs';
import {chmod, copyFile, lstat, mkdir, open, readdir, realpath, unlink} from 'node:fs/promises';
import path from 'node:path';

const controlName='state-control.sqlite';
const generation=/^index-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.sqlite$/;
const format='moonfriction.monitor-state.v1';

async function checksum(file, flush) {
  const attrs=await lstat(file);
  if (!attrs.isFile() || attrs.nlink!==1) throw Error('Expected a private monitor index file');
  const handle=await open(file,flush?'r+':'r');
  try {
    if (flush) await handle.sync();
    const hash=createHash('sha256');
    const buffer=Buffer.allocUnsafe(512*1024);
    for (;;) {
      const {bytesRead}=await handle.read(buffer,0,buffer.length);
      if (!bytesRead) break;
      hash.update(buffer.subarray(0,bytesRead));
    }
    return hash.digest('hex');
  } finally { await handle.close(); }
}

async function removeGeneration(dir,name) {
  if (!generation.test(name)) throw Error('Invalid monitor generation');
  // A reader may still hold a handle on Windows. Retry on the next run.
  await unlink(path.join(dir,name)).catch(error=>{
    if (!['ENOENT','EPERM','EACCES','EBUSY'].includes(error.code)) throw error;
  });
}

async function openControl(dir,DatabaseSync) {
  await mkdir(dir,{recursive:true,mode:0o700});
  if (!(await lstat(dir)).isDirectory()) throw Error('Use a dedicated monitor state directory');
  const names=await readdir(dir);
  if (names.length && !names.includes(controlName))
    throw Error('Expected a new or existing monitor state directory');
  for (const file of names) {
    if (file===controlName || file===controlName+'-journal') {
      const attrs=await lstat(path.join(dir,file));
      if (!attrs.isFile() || attrs.nlink!==1) throw Error('Invalid monitor control file');
    } else if (!generation.test(file)) {
      throw Error('Unrecognized file in monitor state directory');
    }
  }
  const file=path.join(dir,controlName);
  const control=new DatabaseSync(file);
  try {
    await chmod(file,0o600);
    control.exec('PRAGMA trusted_schema=OFF; PRAGMA synchronous=FULL; BEGIN IMMEDIATE;');
    const id=control.prepare('PRAGMA application_id').get().application_id;
    if (id===0 && !control.prepare('SELECT 1 FROM sqlite_master').get()) {
      if ((await readdir(dir)).some(n=>generation.test(n)))
        throw Error('Checkpoint control is missing or damaged');
      control.exec(`PRAGMA application_id=1296454453;
        CREATE TABLE head(id INTEGER PRIMARY KEY CHECK(id=1), format TEXT, image TEXT, digest TEXT,
          deliveries INTEGER, memory INTEGER, policy TEXT);
        COMMIT; BEGIN IMMEDIATE;`);
    } else if (id!==1296454453) throw Error('Unrecognized monitor checkpoint');
    return control;
  } catch (error) { control.close(); throw error; }
}

// Holding the writer lock through validation prevents a concurrent append
// from winning a race with a shorter plan. The history receipts remain a
// separate input commitment and work with either replay engine.
export async function withMonitorState(options,compute,emit) {
  return withCheckpoint(options, {
    format,
    prepare(prefix) {
      if (prefix>options.frameCount) throw Error('Checkpoint history cannot be shortened');
      return {revision:options.frameCount};
    },
    compute,
    check(reader) {
      if (reader.prepare('SELECT count(*) n FROM timeline').get().n!==options.frameCount)
        throw Error('Checkpoint timeline mismatch');
    },
    emit
  });
}

// A second consumer (field lineage) advances a revision only if content
// changed. Let it inspect the verified image before making a private copy.
export async function withCheckpoint(options,{format,prepare,compute,check,emit}) {
  const {DatabaseSync}=await import('node:sqlite');
  const dir=path.resolve(options.stateDir);
  const control=await openControl(dir,DatabaseSync);
  let reader,working;
  try {
    const head=control.prepare('SELECT * FROM head WHERE id=1').get();
    const prefix=head?.deliveries??0;
    let original;
    if (head) {
      if (head.format!==format || !generation.test(head.image) || !Number.isSafeInteger(prefix) || prefix<1)
        throw Error('Invalid monitor checkpoint metadata');
      if (head.policy!==options.policyHash || head.memory!==options.memoryMiB)
        throw Error('Checkpoint policy or --memory-mib changed. Use a new --state-dir.');
      original=path.join(dir,head.image);
      if (await checksum(original,false)!==head.digest)
        throw Error('Checkpoint checksum mismatch. Rebuild from original inputs in a new --state-dir.');
    }
    for (const file of await readdir(dir)) {
      if (generation.test(file) && file!==head?.image) await removeGeneration(dir,file);
    }
    let prepared;
    if (original) {
      const prior=new DatabaseSync(original,{readOnly:true});
      try {
        prior.exec('PRAGMA trusted_schema=OFF; BEGIN;');
        prepared=await prepare(prefix,prior);
      } finally { prior.close(); }
    } else prepared=await prepare(0,null);
    const {revision}=prepared;
    if (!Number.isSafeInteger(revision) || revision<1 || revision<prefix)
      throw Error('Invalid checkpoint revision');
    const same=prefix===revision;
    const name=same?head.image:'index-'+randomUUID()+'.sqlite';
    const file=path.join(dir,name);
    if (!same) {
      if (original) {
        // FICLONE is an optimization. Other filesystems use a regular copy.
        await copyFile(original,file,constants.COPYFILE_EXCL|constants.COPYFILE_FICLONE);
      } else {
        const h=await open(file,'wx',0o600);
        await h.close();
      }
      working=name;
    }
    const result=await compute({databasePath:file,readOnly:same,prefix,prepared});
    if (!same) {
      const sha=await checksum(file,true);
      if (process.platform!=='win32') {
        const parent=await open(await realpath(dir),'r');
        try { await parent.sync(); } finally { await parent.close(); }
      }
      control.prepare('INSERT OR REPLACE INTO head VALUES(1,?,?,?,?,?,?)')
        .run(format,name,sha,revision,options.memoryMiB,options.policyHash);
    }
    // Pin the reader before releasing the lock. On POSIX it can finish
    // streaming the old inode even if a later writer has already replaced it.
    reader=new DatabaseSync(file,{readOnly:true});
    reader.exec('PRAGMA trusted_schema=OFF; BEGIN;');
    check(reader,revision);
    control.exec('COMMIT');
    working=null;
    // Prune under a fresh write lock, never deleting a concurrent head.
    if (original && !same) {
      try {
        control.exec('BEGIN IMMEDIATE');
        await removeGeneration(dir,head.image);
        control.exec('COMMIT');
      } catch { if (control.isTransaction) control.exec('ROLLBACK'); }
    }
    return await emit(reader,result);
  } finally {
    try {
      if (reader) reader.close();
      if (working) await removeGeneration(dir,working);
    } finally { control.close(); }
  }
}
