import {createHash} from 'node:crypto';
import {DatabaseSync} from 'node:sqlite';

// MFS1. Bump both the format and the contract when changing the typed key encoding.
const applicationId = 0x4d465331;
export const sha = value => createHash('sha256').update(value).digest('hex');
const emptyDigest = () => Buffer.alloc(32);
function mix(digest, key, count) {
  if (!count) return;
  const term = createHash('sha256').update(JSON.stringify([key, count])).digest();
  for (let i = 0; i < digest.length; i++) digest[i] ^= term[i];
}

export class SnapshotStore {
  constructor(file, create = false) {
    this.db = new DatabaseSync(file);
    try {
      this.db.exec('PRAGMA busy_timeout=10000; PRAGMA foreign_keys=ON; PRAGMA trusted_schema=OFF; PRAGMA synchronous=FULL');
      if (create) {
        this.db.exec(`PRAGMA application_id=${applicationId}; PRAGMA user_version=1;
          CREATE TABLE state(body TEXT NOT NULL, digest TEXT NOT NULL);
          CREATE TABLE shards(path TEXT PRIMARY KEY, hash TEXT NOT NULL, size INTEGER NOT NULL,
            rows INTEGER NOT NULL, lf INTEGER NOT NULL, keyDigest TEXT NOT NULL) WITHOUT ROWID;
          CREATE TABLE keys(path TEXT NOT NULL REFERENCES shards(path) ON DELETE CASCADE,
            k TEXT NOT NULL, n INTEGER NOT NULL CHECK(n>0), PRIMARY KEY(path,k)) WITHOUT ROWID;
          CREATE INDEX lookup ON keys(k);
        `);
      } else if (this.db.prepare('PRAGMA application_id').get().application_id !== applicationId ||
                 this.db.prepare('PRAGMA user_version').get().user_version !== 1) {
        throw Error('Unsupported snapshot format or key encoding version');
      }
    } catch (error) { this.db.close(); throw error; }
  }

  shards() { return this.db.prepare('SELECT * FROM shards ORDER BY path').iterate(); }

  seal(body) {
    // Preserve the MFS1 bytes of JSON.stringify([body, orderedTuples]).
    // Keep the column order explicit and never materialize all shard objects.
    const hash = createHash('sha256').update('[').update(JSON.stringify(body)).update(',[');
    const rows = this.db.prepare('SELECT path,hash,size,rows,lf,keyDigest FROM shards ORDER BY path');
    rows.setReturnArrays?.(true);
    let separator = '';
    for (const s of rows.iterate()) {
      const tuple = Array.isArray(s) ? s : [s.path,s.hash,s.size,s.rows,s.lf,s.keyDigest];
      hash.update(separator + JSON.stringify(tuple));
      separator = ',';
    }
    return hash.update(']]').digest('hex');
  }

  state() {
    const row = this.db.prepare('SELECT body,digest FROM state').get();
    if (!row || this.seal(row.body) !== row.digest) throw Error('Snapshot metadata checksum mismatch');
    return JSON.parse(row.body);
  }

  save(state) {
    const body = JSON.stringify(state);
    this.db.exec('DELETE FROM state');
    this.db.prepare('INSERT INTO state VALUES (?,?)').run(body, this.seal(body));
  }

  // Collect counts on disk, so both replacement and append need bounded JS memory.
  stage() {
    this.db.exec(`CREATE TEMP TABLE IF NOT EXISTS incoming(k TEXT PRIMARY KEY,n INTEGER) WITHOUT ROWID;
      DELETE FROM incoming`);
    const add = this.db.prepare('INSERT INTO incoming VALUES (?,1) ON CONFLICT(k) DO UPDATE SET n=n+1');
    return key => add.run(key);
  }

  applyShard(shard, previous, append) {
    const db = this.db;
    if (!previous) db.prepare('INSERT INTO shards VALUES (?,?,?,?,?,?)')
      .run(shard.path,shard.hash,shard.size,shard.rows,shard.lf,'');
    const digest = previous ? Buffer.from(previous.keyDigest,'hex') : emptyDigest();
    // Materialize differences before modifying keys. A key can occur in several shards.
    db.exec(`DROP TABLE IF EXISTS temp.delta;
      CREATE TEMP TABLE delta(k TEXT PRIMARY KEY, oldN INTEGER, newN INTEGER) WITHOUT ROWID`);
    const newCount = append ? 'i.n+coalesce(s.n,0)' : 'i.n';
    db.prepare(`INSERT INTO delta SELECT i.k,coalesce(s.n,0),${newCount}
      FROM incoming i LEFT JOIN keys s ON s.path=? AND s.k=i.k
      WHERE ${newCount}!=coalesce(s.n,0)`).run(shard.path);
    if (!append && previous) db.prepare(`INSERT INTO delta SELECT k,n,0 FROM keys s
      WHERE path=? AND NOT EXISTS (SELECT 1 FROM incoming i WHERE i.k=s.k)`).run(shard.path);
    let changed = 0;
    for (const {k,oldN,newN} of db.prepare('SELECT * FROM delta').iterate()) {
      mix(digest,k,oldN); mix(digest,k,newN); changed++;
    }
    db.prepare('DELETE FROM keys WHERE path=? AND k IN (SELECT k FROM delta WHERE newN=0)').run(shard.path);
    db.prepare(`INSERT INTO keys SELECT ?,k,newN FROM delta WHERE newN>0
      ON CONFLICT(path,k) DO UPDATE SET n=excluded.n`).run(shard.path);
    db.prepare('UPDATE shards SET hash=?,size=?,rows=?,lf=?,keyDigest=? WHERE path=?')
      .run(shard.hash,shard.size,shard.rows,shard.lf,digest.toString('hex'),shard.path);
    return changed;
  }

  verify() {
    const state = this.state();
    if (this.db.prepare('PRAGMA integrity_check').get().integrity_check !== 'ok' ||
        this.db.prepare('PRAGMA foreign_key_check').get()) throw Error('Snapshot SQLite integrity check failed');
    const keys = this.db.prepare('SELECT k,n FROM keys WHERE path=?');
    for (const shard of this.db.prepare('SELECT path,keyDigest FROM shards ORDER BY path').iterate()) {
      const digest = emptyDigest();
      for (const {k,n} of keys.iterate(shard.path)) mix(digest,k,n);
      if (digest.toString('hex') !== shard.keyDigest) throw Error('Snapshot key checksum mismatch: ' + shard.path);
    }
    return {ok:true, revision:state.revision, target:state.target, fields:state.fields};
  }
}
