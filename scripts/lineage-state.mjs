// One checkpoint is the comparison of two named snapshots. Revisions edit
// either side in place. No shortcut is based on a timestamp or a row count.
import {createHash} from 'node:crypto';
import {lstat, open, realpath, stat} from 'node:fs/promises';
import path from 'node:path';
import {shard_inventory_root,shard_receipt} from '../_build/js/release/build/src/api/api.js';
import {scanCsv} from './disk-csv.mjs';
import {withCheckpoint} from './monitor-state.mjs';
import {sha} from './snapshot-store.mjs';
import {parsePlan} from './strict-plan.mjs';
import {withTraceDatabase} from './trace-external.mjs';
import {readRegular,shape} from './trace.mjs';

const format='moonfriction.lineage-state.v1';
const logical=p=>path.posix.normalize(p);
const sideName=(t,s)=>(s?'a':'b')+t;
function* slots(graph) {
  for (const spec of graph.tables) for (const s of [0,1]) {
    const relative=s?spec.table.after:spec.table.before;
    yield {spec,s,relative,key:logical(relative),tab:sideName(spec.t,s)};
  }
}

function inventory(graph,files) {
  const result=new Map();
  for (const {spec,s,key} of slots(graph)) {
    const stamp=files[spec.t][s];
    if (result.has(key) && result.get(key)!==stamp.sha256) throw Error('Repeated input changed: '+key);
    result.set(key,stamp.sha256);
  }
  return result;
}

// The content root is MFD1, including singleton and partial last groups.
// Bind the policy into a separate receipt: the same bytes can mean a
// different graph if keys, projections, directions or copy modes change.
function seal(policy,items,revision) {
  if (revision>2147483647) throw Error('Checkpoint revision overflow');
  const root=shard_inventory_root([...items.keys()],[...items.values()],sha);
  const mfd=shard_receipt(items.size,revision,root,sha);
  if (!root || !mfd) throw Error('Invalid shard inventory');
  return {revision,root,receipt:sha([format,policy,mfd].join('/'))};
}

const identity=s=>[s.dev,s.ino,s.size,s.mtimeNs,s.ctimeNs].join('/');
async function hashFile(filename) {
  const initial=await stat(filename,{bigint:true});
  if (!initial.isFile()) throw Error('Expected regular file: '+filename);
  const file=await open(filename,'r');
  try {
    const hash=createHash('sha256'),buffer=Buffer.allocUnsafe(256*1024);
    let bytes=0;
    while (true) {
      const {bytesRead:n}=await file.read(buffer,0,buffer.length);
      if (!n) break;
      hash.update(buffer.subarray(0,n));
      bytes+=n;
    }
    const after=await file.stat({bigint:true});
    if (BigInt(bytes)!==initial.size || identity(after)!==identity(initial))
      throw Error('Changed during verification: '+filename);
    return hash.digest('hex');
  } finally { await file.close(); }
}

async function selected(options,receipt,items) {
  const raw=await readRegular(options.changes,1024*1024,'Change list');
  if (sha(raw)!==options.expected) throw Error('Change list SHA-256 mismatch');
  const list=parsePlan(new TextDecoder('utf-8',{fatal:true}).decode(raw));
  shape(list,['base','files'],'Change list');
  if (list.base!==receipt) throw Error('Stale or unrelated base receipt');
  if (!Array.isArray(list.files)) throw Error('Expected a complete list of [path,sha256] pairs');
  const update=new Map();
  for (const row of list.files) {
    if (!Array.isArray(row) || row.length!==2 || !items.has(row[0]) || update.has(row[0]) ||
        typeof row[1]!=='string' || !/^[0-9a-f]{64}$/.test(row[1])) throw Error('Unknown, duplicate or invalid changed input');
    update.set(...row);
  }
  return update;
}

function prepareUpdate(graph,base,options,policy,op) {
  return async (prefix,prior)=>{
    if (!prior) {
      if (options.changes) throw Error('Create an initial full checkpoint before using --changes');
      return {revision:1};
    }
    const meta=prior.prepare('SELECT * FROM input_state').get();
    const files=JSON.parse(meta.files);
    const items=inventory(graph,files);
    const {receipt}=seal(policy,items,prefix);
    if (meta.receipt!==receipt || meta.revision!==prefix) throw Error('Lineage receipt mismatch');
    const listed=options.changes?await selected(options,receipt,items):null;
    const delta=new Map();
    for (const [name,old] of items) {
      if (listed && !listed.has(name)) continue;
      const filename=await op.sourceFile(base,name);
      const hash=await hashFile(filename);
      if (listed && hash!==listed.get(name)) throw Error('Changed input SHA-256 mismatch: '+name);
      if (hash!==old) delta.set(name,{filename,hash});
    }
    return {revision:prefix+Number(delta.size>0),delta,files,verified:listed?.size??items.size};
  };
}

function indexes(db,graph) {
  db.exec(`CREATE TABLE input_state(revision INTEGER,files TEXT,receipt TEXT);
    CREATE INDEX target_sources ON visited(id,root,sf);
    CREATE INDEX reverse_links ON links(c,p);`);
  for (const {spec,tab} of slots(graph)) for (const {i} of spec.refs)
    db.exec(`CREATE INDEX ${tab}_ref${i} ON ${tab}(q${i},k)`);
}

// Compare incoming projections to the same record ordinal. Stage only edits,
// additions and the deleted tail. Inserting a line can also move many spans:
// all old and new identities at those ordinals must be revisited.
async function replace(db,slot,file,memory,op,stats) {
  const {spec,tab,relative}=slot;
  const cols=['id','k','lo','hi',...spec.refs.map(r=>'q'+r.i),...spec.fields.map((_,i)=>'v'+i)];
  const names=cols.join(',');
  db.exec(`CREATE TEMP TABLE patch AS SELECT * FROM ${tab} WHERE 0; BEGIN`);
  const add=db.prepare(`INSERT INTO patch SELECT ${names} FROM
    (SELECT ${cols.map(k=>'? AS '+k).join(',')}) x WHERE NOT EXISTS
    (SELECT 1 FROM ${tab} o WHERE o.id=x.id AND ${cols.slice(1).map(k=>'o.'+k+' IS x.'+k).join(' AND ')})`);
  const proj=op.projection(spec,relative,memory);
  let id=0;
  const stamp=await scanCsv(file.filename,{memoryMiB:memory,columns:proj.columns,onHeader:proj.onHeader,
    onRow:(cells,lo,hi)=>add.run(++id,...proj.values(cells,lo,hi))});
  if (stamp.sha256!==file.hash || id!==stamp.rows) throw Error('Source changed after verification: '+relative);
  const t=spec.t;
  db.exec(`INSERT OR IGNORE INTO dirty SELECT ${t},k FROM ${tab} WHERE id>${id};
    INSERT OR IGNORE INTO dirty SELECT ${t},o.k FROM patch x CROSS JOIN ${tab} o ON o.id=x.id;
    INSERT OR IGNORE INTO dirty SELECT ${t},k FROM patch;`);
  stats.parsed_rows+=stamp.rows;
  stats.edited_slots+=db.prepare('SELECT count(*) n FROM patch').get().n+
    db.prepare(`DELETE FROM ${tab} WHERE id>?`).run(id).changes;
  db.exec(`INSERT OR REPLACE INTO ${tab} SELECT * FROM patch; COMMIT; DROP TABLE patch`);
  return stamp;
}

function refreshIdentities(db,graph) {
  // Preserve IDs for old keys until all incoming paths have been invalidated.
  db.exec(`BEGIN;
    CREATE TEMP TABLE scope(id INTEGER PRIMARY KEY);
    CREATE TEMP TABLE counts(k TEXT PRIMARY KEY,oc,nc,oi,ni) WITHOUT ROWID;
    INSERT OR IGNORE INTO nodes(t,k,cls) SELECT t,k,0 FROM dirty;`);
  for (const {t} of graph.tables) {
    db.exec(`DELETE FROM counts;
      INSERT INTO counts SELECT d.k,
        (SELECT count(*) FROM b${t} WHERE k=d.k),(SELECT count(*) FROM a${t} WHERE k=d.k),
        (SELECT min(id) FROM b${t} WHERE k=d.k),(SELECT min(id) FROM a${t} WHERE k=d.k)
        FROM dirty d WHERE d.t=${t};
      UPDATE nodes SET (oc,nc,oi,ni,cls)=(SELECT c.oc,c.nc,c.oi,c.ni,
        coalesce((SELECT cls FROM identities WHERE blank=(substr(c.k,1,1)='0')
          AND oc=min(c.oc,2) AND nc=min(c.nc,2)),0)
        FROM counts c WHERE c.k=nodes.k) WHERE id IN (
        SELECT n.id FROM counts c CROSS JOIN nodes n ON n.t=${t} AND n.k=c.k);`);
  }
  db.exec(`INSERT INTO scope SELECT n.id FROM dirty d CROSS JOIN nodes n ON n.t=d.t AND n.k=d.k;`);
  // Include children of previously missing/ambiguous parents, which have no
  // usable edge in the old graph. Inspect reverse references on BOTH sides.
  for (const {parent,child,i} of graph.relations) for (const s of [0,1]) {
    const table=sideName(child.t,s);
    db.exec(`INSERT OR IGNORE INTO scope SELECT n.id FROM dirty d
      CROSS JOIN ${table} x INDEXED BY ${table}_ref${i} ON x.q${i}=d.k
      CROSS JOIN nodes n ON n.t=${child.t} AND n.k=x.k WHERE d.t=${parent.t}`);
  }
}

function refreshEdges(db,graph,op,stats) {
  // A path may disappear through the old edge OR appear through the new
  // parent. Mark roots reaching either endpoint using the old forest before
  // changing any predecessor. Dangling/conflicted references have no p.
  const endpoints=`INSERT OR IGNORE INTO cut SELECT e.p FROM scope d
    CROSS JOIN links e ON e.c=d.id WHERE e.p IS NOT NULL AND (e.result&16)!=0`;
  db.exec(`CREATE TEMP TABLE cut(id INTEGER PRIMARY KEY);
    INSERT INTO cut SELECT id FROM scope; ${endpoints};
    DELETE FROM roots WHERE id IN (SELECT id FROM scope);
    DELETE FROM issues WHERE c IN (SELECT id FROM scope);
    DELETE FROM links WHERE c IN (SELECT id FROM scope);
    DELETE FROM nodes WHERE id IN (SELECT id FROM scope) AND oc=0 AND nc=0;`);
  for (const s of graph.tables) op.changed(db,s,'scope d CROSS JOIN nodes n ON n.id=d.id');
  for (const r of graph.relations) op.relate(db,r,'scope d CROSS JOIN nodes c ON c.id=d.id');
  for (const m of graph.maps) op.copies(db,m,'scope d CROSS JOIN links e ON e.c=d.id',' AND c IN (SELECT id FROM scope)');
  db.exec(`${endpoints};
    CREATE TEMP TABLE reset(id INTEGER,f INTEGER,PRIMARY KEY(id,f)) WITHOUT ROWID;
    INSERT OR IGNORE INTO reset SELECT v.root,v.sf FROM cut c CROSS JOIN visited v ON v.id=c.id;
    INSERT OR IGNORE INTO reset SELECT r.id,r.f FROM cut c CROSS JOIN roots r ON r.id=c.id;
    INSERT OR IGNORE INTO reset SELECT v.root,v.sf FROM scope d CROSS JOIN visited v ON v.root=d.id;
    DELETE FROM visited WHERE (root,sf) IN (SELECT id,f FROM reset);
    CREATE TEMP TABLE starts(id INTEGER,f INTEGER,changed,PRIMARY KEY(id,f)) WITHOUT ROWID;
    INSERT INTO starts SELECT r.* FROM reset x CROSS JOIN roots r ON r.id=x.id AND r.f=x.f; COMMIT`);
  stats.dirty_keys=db.prepare('SELECT count(*) n FROM dirty').get().n;
  stats.rechecked_keys=db.prepare('SELECT count(*) n FROM scope').get().n;
  stats.replayed_roots=db.prepare('SELECT count(*) n FROM starts').get().n;
  stats.reused_pairs=db.prepare('SELECT count(*) n FROM visited').get().n;
  if (stats.replayed_roots) op.walk(db,'starts');
}

export async function incrementalLineage(plan,base,options,graph,op) {
  if (options.events) {
    const directory=await realpath(path.dirname(options.events));
    const folder=await realpath(options.stateDir).catch(()=>path.resolve(options.stateDir));
    if (directory===folder) throw Error('Keep events outside --state-dir');
    await lstat(options.events).then(()=>{throw Error('Event file already exists');},e=>{
      if (e.code!=='ENOENT') throw e;
    });
  }
  const policyHash=sha(JSON.stringify([format,base,plan,options.memoryMiB]));
  const stats={coverage:options.changes?'trusted-list':'full',parsed_rows:0,edited_slots:0,
    dirty_keys:0,rechecked_keys:0,replayed_roots:0,reused_pairs:0};
  return withCheckpoint({...options,policyHash},{
    format,
    prepare:prepareUpdate(graph,base,options,policyHash,op),
    async compute({databasePath,readOnly,prefix,prepared}) {
      if (readOnly) return {files:prepared.files,verified:prepared.verified,mode:'reuse'};
      return withTraceDatabase({...options,databasePath},async (db,memory)=>{
        db.exec('PRAGMA trusted_schema=OFF');
        op.init(db,graph);
        let {files,delta,verified,revision}=prepared;
        if (!prefix) {
          files=await op.load(db,graph,base,memory);
          op.connect(db,graph);
          op.walk(db);
          indexes(db,graph);
          verified=inventory(graph,files).size;
          stats.parsed_rows=files.flat().reduce((sum,x)=>sum+x.rows,0);
          stats.rechecked_keys=db.prepare('SELECT count(*) n FROM nodes').get().n;
          stats.replayed_roots=db.prepare('SELECT count(*) n FROM roots').get().n;
        } else {
          db.exec('CREATE TEMP TABLE dirty(t INTEGER,k TEXT,PRIMARY KEY(t,k)) WITHOUT ROWID');
          for (const slot of slots(graph)) if (delta.has(slot.key)) {
            files[slot.spec.t][slot.s]=await replace(db,slot,delta.get(slot.key),memory,op,stats);
          }
          refreshIdentities(db,graph);
          refreshEdges(db,graph,op,stats);
        }
        const state=seal(policyHash,inventory(graph,files),revision);
        db.exec('DELETE FROM input_state');
        db.prepare('INSERT INTO input_state VALUES(?,?,?)').run(revision,JSON.stringify(files),state.receipt);
        return {files,verified,mode:prefix?'update':'build'};
      });
    },
    check(reader,revision) {
      const row=reader.prepare('SELECT revision FROM input_state').get();
      if (row?.revision!==revision) throw Error('Unexpected lineage revision');
    },
    emit(db,{files,verified,mode}) {
      const metadata=db.prepare('SELECT revision,receipt FROM input_state').get();
      const items=inventory(graph,files);
      const info=seal(policyHash,items,metadata.revision);
      if (info.receipt!==metadata.receipt) throw Error('Invalid lineage checkpoint receipt');
      db.exec('PRAGMA temp_store=FILE; PRAGMA mmap_size=0; PRAGMA cache_size=-'+(512*options.memoryMiB));
      const result=op.reportGraph(db,graph,files,options);
      if (mode==='reuse') stats.reused_pairs=result.report.report.affected_count;
      result.report.report.checkpoint={...info,mode,files:items.size,verified_files:verified,...stats};
      return result;
    }
  });
}
