#!/usr/bin/env node
// MFD1 authenticates a fixed inventory. The SQLite cache is never its own
// trust anchor. See docs/SHARD-INTEGRITY.md for the scope of each operation.
import {createHash} from 'node:crypto';
import {DatabaseSync} from 'node:sqlite';
import {closeSync, constants, fstatSync, fsyncSync, linkSync, lstatSync, mkdtempSync,
  openSync, readdirSync, readSync, realpathSync, rmSync} from 'node:fs';
import {parsePlan} from './strict-plan.mjs';
import path from 'node:path';
import {parseArgs} from 'node:util';
import {sha} from './snapshot-store.mjs';
import {safe_resource_path, shard_leaf, shard_parent, shard_receipt, verify_shard_proof}
  from '../_build/js/release/build/src/api/api.js';

const applicationId = 0x4d464431;
const digest = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const positive = n => Number.isInteger(n) && n > 0 && n <= 2147483647;
const stamp = s => [s.dev,s.ino,s.size,s.mtimeNs,s.ctimeNs].join('/');
const stat = file => lstatSync(file,{bigint:true});

const readFlags = constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK;

// Inspect the file before opening it so an idle pipe cannot block a writer.
// A bounded descriptor read also limits a file that grows after the first stat.
function jsonFile(file, limit = 16 * 1024 * 1024) {
  const info = stat(file);
  if (!info.isFile() || info.size > BigInt(limit)) {
    throw Error('Expected a regular JSON file of at most ' + limit + ' bytes: ' + file);
  }
  const before = stamp(info);
  const fd = openSync(file,readFlags);
  try {
    if (stamp(fstatSync(fd,{bigint:true})) !== before) throw Error('JSON file replaced: ' + file);
    const bytes = Buffer.allocUnsafe(Number(info.size) + 1);
    let used = 0;
    while (used < bytes.length) {
      const n = readSync(fd,bytes,used,bytes.length-used,null);
      if (!n) break;
      used += n;
    }
    if (BigInt(used) !== info.size || stamp(fstatSync(fd,{bigint:true})) !== before ||
        stamp(stat(file)) !== before) throw Error('JSON file changed: ' + file);
    return parsePlan(new TextDecoder('utf-8',{fatal:true}).decode(bytes.subarray(0,used)));
  } finally { closeSync(fd); }
}

function validatePath(name) {
  if (typeof name !== 'string' || !name.isWellFormed() || !safe_resource_path(name) ||
      name.split('/').some(part => !part || part === '.' ||
        (process.platform === 'win32' && (/[<>:"|?*\x00-\x1f]|[. ]$/.test(part) ||
        /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i.test(part))))) {
    throw Error('Invalid shard path: ' + name);
  }
}

// Metadata only guards against concurrent changes. Every file counted as
// checked is actually opened and hashed, including equal-size replacements.
class Delivery {
  watched = new Map();
  listings = new Map();
  buffer = Buffer.allocUnsafe(128 * 1024);
  bytes = 0;
  constructor(dir) {
    this.dir = realpathSync.native(dir);
    this.watchDirectory(this.dir);
  }
  watchDirectory(file) {
    if (!this.watched.has(file)) {
      const info = stat(file);
      if (!info.isDirectory()) throw Error('Expected a directory without symlinks: ' + file);
      this.watched.set(file, stamp(info));
    }
  }
  inventory() {
    const names = [];
    const visit = (dir, prefix) => {
      this.watchDirectory(dir);
      for (const entry of readdirSync(dir, {encoding:'buffer', withFileTypes:true})) {
        const part = entry.name.toString('utf8');
        if (!Buffer.from(part).equals(entry.name)) throw Error('Expected UTF-8 filenames');
        const name = prefix + part;
        validatePath(name);
        if (entry.isDirectory()) visit(path.join(dir,part), name + '/');
        else if (entry.isFile()) names.push(Buffer.from(name));
        else throw Error('Unexpected link or special file: ' + name);
      }
    };
    visit(this.dir, '');
    return names.sort(Buffer.compare).map(b => b.toString());
  }
  // A successful open can match a different spelling on case-insensitive
  // or Unicode-normalizing filesystems. Read each visited directory at most
  // once per selection. Full scans already checked the raw inventory.
  checkEntry(dir, part) {
    if (!this.listings.has(dir)) {
      const names = new Set();
      for (const raw of readdirSync(dir,{encoding:'buffer'})) names.add(raw.toString('hex'));
      this.listings.set(dir,names);
    }
    if (!this.listings.get(dir).has(Buffer.from(part).toString('hex'))) {
      throw Error('Missing exact directory entry: ' + path.join(dir,part));
    }
  }
  read(name, selected = false) {
    validatePath(name);
    let dir = this.dir;
    const parts = name.split('/');
    for (let i = 0; i < parts.length; i++) {
      if (selected) this.checkEntry(dir,parts[i]);
      if (i + 1 === parts.length) break;
      dir = path.join(dir,parts[i]);
      this.watchDirectory(dir);
    }
    return this.hashFile(path.join(this.dir,name),name);
  }
  hashFile(file, name) {
    const info = stat(file);
    if (!info.isFile() || info.nlink !== 1n) throw Error('Expected a regular file with no aliases: ' + name);
    const before = stamp(info);
    const fd = openSync(file,readFlags);
    try {
      if (stamp(fstatSync(fd,{bigint:true})) !== before) throw Error('File replaced: ' + name);
      this.watched.set(file, before);
      const hash = createHash('sha256');
      let size = 0;
      for (;;) {
        const n = readSync(fd, this.buffer, 0, this.buffer.length, null);
        if (!n) break;
        hash.update(this.buffer.subarray(0,n));
        size += n;
        if (size > info.size) throw Error('Length changed: ' + name);
      }
      if (BigInt(size) !== info.size) throw Error('Length changed: ' + name);
      this.bytes += size;
      return hash.digest('hex');
    } finally { closeSync(fd); }
  }
  finish() {
    for (const [file, before] of this.watched) {
      if (stamp(stat(file)) !== before) throw Error('Input changed during operation: ' + file);
    }
  }
}

function initialize(db) {
  db.exec(`PRAGMA application_id=${applicationId}; PRAGMA user_version=1;
    CREATE TABLE head(id INTEGER PRIMARY KEY CHECK(id=1), count INTEGER NOT NULL,
      revision INTEGER NOT NULL, root TEXT NOT NULL) STRICT;
    CREATE TABLE files(slot INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, hash TEXT NOT NULL) STRICT;
    CREATE TABLE nodes(level INTEGER NOT NULL, slot INTEGER NOT NULL, hash TEXT NOT NULL,
      PRIMARY KEY(level,slot)) STRICT, WITHOUT ROWID;`);
}

function load(db, expected) {
  if (db.prepare('PRAGMA application_id').get().application_id !== applicationId ||
      db.prepare('PRAGMA user_version').get().user_version !== 1) throw Error('Expected an MFD1 store');
  if (db.prepare("SELECT 1 FROM sqlite_schema WHERE type IN ('trigger','view') LIMIT 1").get()) {
    throw Error('Unexpected trigger or view in MFD1 store');
  }
  const head = db.prepare('SELECT count,revision,root FROM head WHERE id=1').get();
  if (!positive(head?.count) || !positive(head.revision) || !digest(expected) ||
      shard_receipt(head.count,head.revision,head.root,sha) !== expected) {
    throw Error('Receipt mismatch: stale revision, wrong store or damaged header');
  }
  return head;
}

// Recompute complete child groups on the selected routes. An unaffected
// sibling subtree contributes its authenticated digest, never its files.
// A null selection means every group, including the final short group.
function fold(db, count, selection, write, proof) {
  const files = db.prepare('SELECT * FROM files WHERE slot>=? AND slot<? ORDER BY slot');
  const rawPath = db.prepare('SELECT CAST(path AS BLOB) AS bytes FROM files WHERE slot=?');
  const nodes = db.prepare('SELECT * FROM nodes WHERE level=? AND slot>=? AND slot<? ORDER BY slot');
  const stored = db.prepare('SELECT hash FROM nodes WHERE level=? AND slot=?');
  const save = db.prepare('INSERT OR REPLACE INTO nodes VALUES(?,?,?)');
  let width = count, active = selection, proofSlot = proof?.index, branches = 0, root;
  for (let level = 1; ; level++) {
    const next = Math.ceil(width / 16);
    const groups = active && new Set(Array.from(active,i => Math.floor(i/16)));
    for (const slot of groups ?? Array.from({length:next}, (_,i) => i)) {
      const start = slot * 16, end = Math.min(width,start+16);
      const rows = level === 1 ? files.all(start,end) : nodes.all(level-1,start,end);
      const label = 'level ' + level + ' slot ' + slot + (level === 1 ? ' near ' + rows[0]?.path : '');
      if (rows.length !== end-start || rows.some((r,i) => r.slot !== start+i)) {
        throw Error('Incomplete metadata at ' + label);
      }
      const children = rows.map(r => {
        if (level !== 1) return r.hash;
        // SQLite TEXT can contain invalid UTF-8. Node decodes those bytes
        // as U+FFFD, which is itself legal in a filename.
        if (r.path.includes('\uFFFD') && !Buffer.from(r.path).equals(rawPath.get(r.slot).bytes)) {
          throw Error('Invalid UTF-8 path at ' + label);
        }
        return shard_leaf(r.path,r.hash,sha);
      });
      root = shard_parent(level,slot,children,sha);
      if (!root) throw Error('Invalid digest at ' + label);
      if (proof) {
        proof.siblings.push(children.filter((_,i) => i !== proofSlot % 16));
        proofSlot = slot;
      }
      if (write) save.run(level,slot,root);
      else if (stored.get(level,slot)?.hash !== root) throw Error('Node checksum mismatch at ' + label);
      branches++;
    }
    if (next === 1) break;
    width = next;
    active = groups;
  }
  if (!selection && db.prepare('SELECT count(*) AS n FROM nodes').get().n !== branches) {
    throw Error('Unexpected extra tree nodes');
  }
  return {root,branches};
}

function selected(db, count, paths) {
  if (!Array.isArray(paths) || !paths.length) throw Error('Expected a nonempty list of paths');
  const lookup = db.prepare('SELECT * FROM files WHERE path=?');
  const rows = new Map();
  for (const name of paths) {
    validatePath(name);
    if (rows.has(name)) throw Error('Duplicate path: ' + name);
    const row = lookup.get(name);
    if (row?.path !== name || row.slot < 0 || row.slot >= count) throw Error('Unknown shard: ' + name);
    rows.set(name,row);
  }
  return [...rows.values()];
}

function run(db, delivery, action, options, plan, names) {
  const creating = action === 'build', updating = action === 'update';
  if (creating) initialize(db);
  const previous = creating ? null : load(db, updating ? plan.base : options.expect);
  const full = !updating && action !== 'prove' && !options.paths;
  const inventory = full && delivery.inventory();
  const count = creating ? inventory.length : previous.count;
  if (!positive(count)) throw Error('Expected 1 to 2147483647 files');
  let revision = previous?.revision ?? 1, root, branches = 0;
  const rows = full ? null : selected(db,count,names);
  const slots = rows && rows.map(r => r.slot);
  const proof = action === 'prove' ? {count,revision,index:slots[0],siblings:[]} : undefined;
  if (!creating) {
    if (full && db.prepare('PRAGMA integrity_check').get().integrity_check !== 'ok') {
      throw Error('SQLite integrity check failed');
    }
    ({root,branches} = fold(db,count,slots,false,proof));
    if (root !== previous.root) throw Error('Tree root mismatch');
  }
  const insert = db.prepare('INSERT INTO files VALUES(?,?,?)');
  const update = db.prepare('UPDATE files SET hash=? WHERE slot=?');
  const mismatches = [], changed = [];
  let checkedFiles = 0, errors = 0;
  function mismatch(path, reason) {
    errors++;
    if (mismatches.length < 32) mismatches.push({path,reason});
  }
  if (creating) {
    for (const name of inventory) insert.run(checkedFiles++,name,delivery.read(name));
  } else if (full) {
    const disk = new Set(inventory);
    let index = 0;
    for (const row of db.prepare('SELECT * FROM files ORDER BY slot').iterate()) {
      if (row.slot !== index++ || index > count) throw Error('Unexpected file slot');
      if (!disk.delete(row.path)) { mismatch(row.path,'missing'); continue; }
      if (delivery.read(row.path) !== row.hash) mismatch(row.path,'checksum');
      checkedFiles++;
    }
    if (index !== count) throw Error('Unexpected file count');
    for (const name of disk) mismatch(name,'unexpected');
  } else {
    for (const [i,row] of rows.entries()) {
      const hash = delivery.read(row.path,true);
      checkedFiles++;
      if (updating) {
        if (hash !== plan.files[i][1]) throw Error('Unapproved file checksum: ' + row.path);
        if (hash !== row.hash) {
          update.run(hash,row.slot);
          changed.push(row.slot);
        }
      } else if (hash !== row.hash) mismatch(row.path,'checksum');
    }
  }
  if (creating || changed.length) {
    if (!creating && !positive(++revision)) throw Error('Revision exhausted');
    const tree = fold(db,count,creating ? null : changed,true);
    root = tree.root;
    branches += tree.branches;
    db.prepare('INSERT OR REPLACE INTO head VALUES(1,?,?,?)').run(count,revision,root);
  }
  delivery.finish();
  return {ok:errors===0,format:'MFD1',action,coverage:full ? 'full' : 'selected',
    count,checkedFiles,checkedBytes:delivery.bytes,branches,changedFiles:changed.length,
    revision,root,receipt:shard_receipt(count,revision,root,sha),
    ...(errors ? {errors,mismatches} : {proof})};
}

function command() {
  const [action,source,store,...args] = process.argv.slice(2);
  const flags = new Map([['build',[]],['verify',['expect','paths']],['update',['trusted-changes']],
    ['prove',['expect','path']],['check-proof',['expect','path']]]).get(action);
  if (!flags || !source || !store) throw Error('See docs/SHARD-INTEGRITY.md for commands');
  const {values, tokens} = parseArgs({args,tokens:true,
    options:Object.fromEntries(flags.map(k => [k,{type:'string'}]))});
  if (flags.some(k => k !== 'paths' && !values[k]) ||
      tokens.some(t => t.kind !== 'option' || !t.value) || tokens.length !== Object.keys(values).length) {
    throw Error('Missing, duplicate or empty option');
  }
  if (action === 'check-proof') {
    validatePath(values.path);
    const {proof} = jsonFile(store,65536);
    // Only --path is a logical shard name. Open the physical argument as
    // supplied, including POSIX parent traversals following a symlink.
    if (process.platform === 'win32') validatePath(path.basename(source));
    const local = new Delivery(path.dirname(source));
    const hash = local.hashFile(source,source);
    local.finish();
    if (!proof || !positive(proof.count) || !positive(proof.revision) || !positive(proof.index+1) ||
        !verify_shard_proof(JSON.stringify(proof),values.path,hash,values.expect,sha)) {
      throw Error('Invalid membership proof: ' + values.path);
    }
    return {ok:true,action,coverage:'selected',path:values.path,receipt:values.expect,hash};
  }
  // Read external JSON before acquiring SQLite locks.
  const plan = action === 'update' ? jsonFile(values['trusted-changes']) : null;
  if (action === 'update' && (!Array.isArray(plan?.files) ||
      !plan.files.every(item => Array.isArray(item) && item.length === 2 && digest(item[1])))) {
    throw Error('Expected a trusted change list with [path, sha256] pairs');
  }
  const names = plan ? plan.files.map(item => item[0]) :
    action === 'prove' ? [values.path] : values.paths ? jsonFile(values.paths) : null;
  const delivery = new Delivery(source);
  // Resolve the parent before joining the filename. Never check a lexically
  // normalized path and then publish or open the database through another.
  const dir = realpathSync.native(path.dirname(store));
  const basename = path.basename(store);
  if (!basename || basename === '.' || basename === '..' || store.endsWith(path.sep) ||
      store.endsWith('/')) throw Error('Expected a SQLite file path');
  const destination = path.join(dir,basename);
  const rel = path.relative(delivery.dir,dir);
  if (rel !== '..' && !rel.startsWith('..'+path.sep) && !path.isAbsolute(rel)) {
    throw Error('Store must be outside the delivery');
  }
  const building = action === 'build';
  if (!building && !stat(destination).isFile()) throw Error('Expected a regular SQLite file');
  const stage = building && mkdtempSync(path.join(dir,'.mfd1-'));
  const file = building ? path.join(stage,'tree.sqlite') : destination;
  try {
    const db = new DatabaseSync(file);
    let result;
    try {
      db.exec('PRAGMA trusted_schema=OFF; PRAGMA busy_timeout=10000; PRAGMA synchronous=FULL;');
      db.exec(building || action === 'update' ? 'BEGIN IMMEDIATE' : 'PRAGMA query_only=ON; BEGIN');
      result = run(db,delivery,action,values,plan,names);
      db.exec('COMMIT');
    } finally { db.close(); }
    if (building) {
      linkSync(file,destination);
      if (process.platform !== 'win32') {
        const fd = openSync(dir,'r');
        try { fsyncSync(fd); } finally { closeSync(fd); }
      }
    }
    return result;
  } finally { if (stage) rmSync(stage,{recursive:true,force:true}); }
}

try {
  const result = command();
  console.log(JSON.stringify(result));
  if (!result.ok) process.exitCode = 1;
} catch (error) {
  console.error(JSON.stringify({ok:false,error:error.message}));
  process.exitCode = 2;
}
