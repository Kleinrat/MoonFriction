// The trace engine owns one private database per replay. Keep histories,
// issue identities and report rows on disk. Only complete projections with
// identical content and policy may be reused after SHA-256 verification.
import {createHash} from 'node:crypto';
import {open, realpath, stat} from 'node:fs/promises';
import {once} from 'node:events';
import path from 'node:path';
import {withTraceDatabase, indexTraceFile, traceIndexed} from './trace-external.mjs';
import {deliveryStatus} from './monitor.mjs';
import {monitor_volume_window, monitor_loss_reason, manifest_external_next_number}
  from '../_build/js/release/build/src/api/api.js';

const unpack = token => JSON.parse(token.slice(1));
const sampleLimit = 50;

async function fingerprint(base, relative) {
  const file = await realpath(path.resolve(base,relative));
  const rel = path.relative(base,file);
  if (rel==='..' || rel.startsWith('..'+path.sep) || path.isAbsolute(rel))
    throw Error('CSV escapes monitor directory: '+relative);
  // Opening a FIFO can wait forever before the handle can be inspected.
  if (!(await stat(file)).isFile()) throw Error('Expected a regular CSV file: '+relative);
  const handle = await open(file,'r');
  try {
    const before = await handle.stat({bigint:true});
    if (!before.isFile()) throw Error('Expected a regular CSV file: '+relative);
    const hash=createHash('sha256');
    const buffer=Buffer.allocUnsafe(256*1024);
    let total=0;
    for (;;) {
      const {bytesRead}=await handle.read(buffer,0,buffer.length);
      if (!bytesRead) break;
      hash.update(buffer.subarray(0,bytesRead));
      total+=bytesRead;
    }
    const after=await handle.stat({bigint:true});
    if (BigInt(total)!==before.size || before.size!==after.size ||
        before.mtimeNs!==after.mtimeNs || before.ctimeNs!==after.ctimeNs)
      throw Error('CSV changed during monitor replay: '+relative);
    return hash.digest('hex');
  } finally { await handle.close(); }
}

function projections(db, memory, saved, rowDelta) {
  const cache=new Map(saved?.files), volumes=new Set(saved?.volumes);
  let serial=saved?.serial??0;
  let indexedFiles=0;
  const reserve=()=>'s'+serial++;
  const lookup=(t,f)=>cache.get(t+'#'+f.sha256);
  const has=(t,f)=>!!lookup(t,f);
  const live=(t,f)=>cache.get(t+'#'+f.sha256)?.tab===f.tab;
  function transfer(t,prev,next) {
    cache.delete(t+'#'+prev.sha256);
    cache.set(t+'#'+next.sha256,next);
    next.reverse=prev.reverse;
    if (!t) volumes.add(next.tab);
  }
  function reverse(policy,files) {
    for (const [i,table] of policy.tables.entries()) {
      const f=files[i];
      if (f.reverse) continue;
      for (const [j,rel] of policy.relationships.entries()) {
        if (rel.child===table.name) db.exec(`CREATE INDEX IF NOT EXISTS ${f.tab}_q${j} ON ${f.tab}(q${j})`);
      }
      f.reverse=true;
    }
  }
  const capture=()=>({serial,files:[...cache],volumes:[...volumes]});
  async function load(base,policy,frame,prior) {
    const inputs=[], hashes=new Map();
    function hash(file) {
      if (!hashes.has(file)) hashes.set(file,fingerprint(base,file));
      return hashes.get(file);
    }
    for (const [t,table] of policy.tables.entries()) {
      const relative=frame.files[table.name];
      const sha=await hash(relative);
      if (prior && await hash(prior.frame.files[table.name])!==prior.hashes[t])
        throw Error('Reference CSV changed during replay: '+prior.frame.files[table.name]);
      const id=t+'#'+sha;
      if (!cache.has(id)) {
        const tab='s'+serial++;
        const refs=policy.relationships.map((rel,i)=>({rel,i})).filter(r=>r.rel.child===table.name);
        const indexed=await indexTraceFile(db,tab,base,relative,table,refs,memory,t===0 ? policy.groups : null);
        if (indexed.sha256!==sha) throw Error('CSV changed during indexing: '+relative);
        if (!t) {
          db.exec(`CREATE TABLE v${tab}(grp TEXT PRIMARY KEY,n INTEGER) WITHOUT ROWID;
            INSERT INTO v${tab} SELECT grp,count(*) FROM ${tab} GROUP BY grp;`);
          volumes.add(tab);
        }
        cache.set(id,indexed);
        indexedFiles++;
      }
      inputs.push(cache.get(id));
    }
    if (rowDelta) reverse(policy,inputs);
    return inputs;
  }

  // Same-day revisions can still displace the latest accepted frame.
  // Older peers need only their grouped counts, not the row or key indexes.
  function prune(states) {
    const keep=new Set(), counts=new Set();
    for (const {history} of states.values()) {
      for (const h of history) counts.add(h.sample[0].tab);
      for (const h of history.slice(-2)) for (const f of h.sample) keep.add(f.tab);
    }
    for (const [id,{tab}] of cache) if (!keep.has(tab)) {
      db.exec(`DROP TABLE g${tab}; DROP TABLE ${tab}`);
      cache.delete(id);
    }
    for (const tab of volumes) if (!counts.has(tab)) {
      db.exec(`DROP TABLE v${tab}`);
      volumes.delete(tab);
    }
  }
  return {load,prune,capture,lookup,has,live,reserve,transfer,reverse,indexedFiles:()=>indexedFiles};
}

function evidence() {
  let bytes=2*1024*1024;
  const counts={};
  function add(name,list,value) {
    const size=Buffer.byteLength(JSON.stringify(value));
    if (list.length>=sampleLimit || size>bytes) return false;
    bytes-=size;
    list.push(value);
    return true;
  }
  return {counts,add};
}

// The sorted UNION is a merge of primary-key cursors. Do not aggregate a
// list of all groups, or concatenate histories into an unbounded JSON field.
function volumes(db,policy,peers,now,samples,details) {
  const n=peers.length;
  const volume={ready:n>=policy.min_history,history_size:n,drops:[]};
  samples.counts.volume_drops=0;
  if (!volume.ready) return volume;
  function score(values,count,includeHealthy) {
    const raw=monitor_volume_window(values,count,policy.min_drop,policy.mad_multiplier,includeHealthy);
    if (raw==='invalid') throw Error('Invalid monitor volume window');
    return raw ? JSON.parse(raw) : null;
  }
  volume.total=score(peers.map(h=>h.sample[0].rows),now.rows,true);
  if (volume.total.alert) db.exec("INSERT INTO issues VALUES('volume_total',-1,'')");
  const insert=db.prepare("INSERT INTO issues VALUES('volume_group',-1,?)");
  const sources=new Map();
  for (const [i,tab] of [...peers.map(h=>h.sample[0].tab),now.tab].entries()) {
    if (!sources.has(tab)) sources.set(tab,[]);
    sources.get(tab).push(i);
  }
  const slots=[...sources.values()];
  const sql=[...sources.keys()].map((tab,i)=>`SELECT grp,n,${i} AS slot FROM v${tab}`)
    .join(' UNION ALL ')+' ORDER BY grp';
  const values=Array(n).fill(0);
  let key=null, current=0;
  function finish() {
    if (key===null) return;
    const alert=score(values,current,false);
    if (!alert) return;
    insert.run(key);
    samples.counts.volume_drops++;
    if (current===0) details.empty_groups++;
    if (volume.drops.length<sampleLimit) {
      alert.group=unpack(key);
      samples.add('volume_drops',volume.drops,alert);
    }
  }
  for (const r of db.prepare(sql).iterate()) {
    if (key!==r.grp) {
      finish();
      values.fill(0);
      current=0;
      key=r.grp;
    }
    for (const i of slots[r.slot]) {
      if (i===n) current=r.n;
      else values[i]=r.n;
    }
  }
  finish();
  return volume;
}

// Full missing identities live in issues. Sort only their decimal suffixes,
// preserving text widths, group and compound prefix without numeric casts.
function omissions(db,policy,before,now,samples) {
  const missing=[], missing_sequences=[];
  const counts=samples.counts;
  counts.missing=counts.missing_sequences=0;
  if (policy.identity!=='stable') return {missing,missing_sequences};
  const q=sql=>db.prepare(sql);
  const previous=q(`SELECT n FROM v${before.tab} WHERE grp=?`);
  const current=q(`SELECT n FROM v${now.tab} WHERE grp=?`);
  db.exec('CREATE TEMP TABLE suffixes(g TEXT,p TEXT,w INTEGER,d TEXT,PRIMARY KEY(g,p,w,d)) WITHOUT ROWID');
  const save=q('INSERT INTO suffixes VALUES(?,?,?,?)');
  const rows=q(`SELECT a.k,a.grp,a.lo,a.hi FROM issues i JOIN g${before.tab} b USING(k)
    JOIN ${before.tab} a ON a.rowid=b.r WHERE i.kind='missing' AND i.idx=-1`);
  for (const r of rows.iterate()) {
    const key=unpack(r.k);
    const end=key.at(-1);
    if (/^[0-9]+$/.test(end)) save.run(r.grp,JSON.stringify(key.slice(0,-1)),end.length,end);
    counts.missing++;
    if (missing.length<sampleLimit) {
      const reason=monitor_loss_reason(previous.get(r.grp).n,current.get(r.grp)?.n??0);
      samples.add('missing',missing,{key,group:unpack(r.grp),old_lines:[r.lo,r.hi],reason,affected_keys:[]});
    }
  }
  let first, last, size=0;
  function finish() {
    if (size<2) return;
    counts.missing_sequences++;
    if (missing_sequences.length<sampleLimit) {
      const prefix=JSON.parse(first.p);
      samples.add('missing_sequences',missing_sequences,{group:unpack(first.g),first_key:[...prefix,first.d],
        last_key:[...prefix,last.d],count:size});
    }
  }
  for (const r of q('SELECT * FROM suffixes ORDER BY g,p,w,d').iterate()) {
    if (!last || r.g!==last.g || r.p!==last.p || r.w!==last.w || !manifest_external_next_number(last.d,r.d)) {
      finish();
      first=r;
      size=0;
    }
    last=r;
    size++;
  }
  finish();
  db.exec('DROP TABLE suffixes');
  return {missing,missing_sequences};
}

// The latest sighting per (period, kind, slot, exact key) distinguishes a
// first appearance, a still-open problem, and a recurrence after recovery.
function transitions(db,policy,state,stamp,volume,samples) {
  const prior=state.stamp??'';
  const lane=state.id;
  const q=sql=>db.prepare(sql);
  const active=q('SELECT count(*) AS n FROM issues').get().n;
  const counts=samples.counts;
  function decode({kind,idx,k}) {
    if (kind==='volume_total') return [kind];
    const key=unpack(k);
    if (kind==='conflict') return [kind,policy.tables[idx].name,key];
    if (kind==='reference') return [kind,idx,key];
    return [kind,key];
  }
  function collect(field,sql,params) {
    const list=[];
    counts[field]=q('SELECT count(*) AS n FROM ('+sql+')').get(...params).n;
    for (const r of q(sql+' LIMIT 50').iterate(...params)) {
      const issue=decode(r);
      if (!samples.add(field,list,field==='recurring'?{issue,previous:r.stamp}:issue)) break;
    }
    return list;
  }
  const join=`SELECT i.kind,i.idx,i.k,j.stamp FROM issues i LEFT JOIN journal j
    ON j.lane=? AND (j.kind,j.idx,j.k)=(i.kind,i.idx,i.k) `;
  const opened=collect('opened',join+'WHERE j.stamp IS NULL',[lane]);
  const recurring=collect('recurring',join+'WHERE j.stamp!=?',[lane,prior]);
  const resolved=collect('resolved',`SELECT j.kind,j.idx,j.k FROM journal j
    WHERE j.lane=? AND j.stamp=? AND NOT EXISTS
    (SELECT 1 FROM issues i WHERE (i.kind,i.idx,i.k)=(j.kind,j.idx,j.k))`,[lane,prior]);
  if (active!==state.activeCount-counts.resolved+counts.opened+counts.recurring)
    throw Error('Inconsistent monitor transition counts');
  q('INSERT OR REPLACE INTO journal SELECT ?,kind,idx,k,? FROM issues').run(lane,stamp);
  const status=deliveryStatus(active,state.activeCount,volume.ready,counts.recurring,counts.resolved);
  state.stamp=stamp;
  return {status,active_count:active,opened,resolved,recurring};
}

function recheck(db,policy,state,now,samples) {
  const unverified_references=[], unverified_missing_keys=[];
  const counts=samples.counts;
  const q=sql=>db.prepare(sql);
  counts.unverified_references=counts.unverified_missing_keys=0;
  if (!state.activeCount) return {unverified_references,unverified_missing_keys};
  const args=[state.id,state.stamp];
  // A conflict can hide an outstanding missing key. Count both problems
  // until the key is unique again, as the in-memory monitor does.
  const keys=`SELECT j.k FROM journal j JOIN issues i
      ON i.kind='conflict' AND i.idx=0 AND i.k=j.k
      WHERE j.lane=? AND j.stamp=? AND j.kind='missing'`;
  counts.unverified_missing_keys=q("INSERT OR IGNORE INTO issues SELECT 'missing',-1,k FROM ("+keys+")").run(...args).changes;
  for (const {k} of q(keys+' LIMIT 50').iterate(...args))
    if (!samples.add('unverified_missing_keys',unverified_missing_keys,unpack(k))) break;

  const tables=new Map(policy.tables.map(({name},i)=>[name,now[i].tab]));
  db.exec('CREATE TEMP TABLE pending(idx INTEGER,k TEXT,reason TEXT)');
  for (const [i,edge] of policy.relationships.entries()) {
    const child=tables.get(edge.child), parent=tables.get(edge.parent);
    // A missing child or a cleared reference does not prove a repair.
    q(`INSERT INTO pending SELECT ${i},j.k,
      CASE WHEN c.c IS NULL THEN 'child_absent' WHEN c.c>1 THEN 'duplicate_child'
        WHEN substr(a.q${i},1,1)='0' THEN 'empty' WHEN p.c IS NULL THEN 'missing'
        ELSE 'ambiguous' END
      FROM journal j LEFT JOIN g${child} c ON c.k=j.k
        LEFT JOIN ${child} a ON a.rowid=c.r
        LEFT JOIN g${parent} p ON p.k=a.q${i}
      WHERE j.lane=? AND j.stamp=? AND j.kind='reference' AND j.idx=${i}
        AND (c.c IS NOT 1 OR substr(a.q${i},1,1)='0' OR p.c IS NOT 1)`).run(...args);
  }
  counts.unverified_references=q('SELECT count(*) n FROM pending').get().n;
  for (const r of q('SELECT * FROM pending ORDER BY idx,k LIMIT 50').iterate()) {
    const item={watch:{relationship:r.idx,key:unpack(r.k)},reason:r.reason};
    if (!samples.add('unverified_references',unverified_references,item)) break;
  }
  db.exec("INSERT OR IGNORE INTO issues SELECT 'reference',idx,k FROM pending; DROP TABLE pending;");
  return {unverified_references,unverified_missing_keys};
}

function makeMonitor(db,memory,options) {
  const persistent=!!options.stateDir;
  const prefix=options.prefix??0;
  const saved=prefix ? JSON.parse(db.prepare('SELECT payload FROM checkpoint WHERE id=1').get().payload) : null;
  if (saved && (saved.ledger.length!==prefix || saved.policy!==options.policyHash))
    throw Error('Incompatible monitor checkpoint');
  const cache=projections(db,memory,saved?.indexes,options.rowDelta);
  const delta={sparse_deliveries:0,changed_rows:0,reused_rows:0,checked_rows:0,fallbacks:{},last:null};
  if (options.patch && (!prefix || prefix+1!==options.frameCount))
    throw Error('A producer delta requires exactly one append to an existing checkpoint');
  if (!prefix) db.exec(`CREATE TABLE journal(lane INTEGER,kind TEXT,idx INTEGER,k TEXT,stamp TEXT NOT NULL,
    PRIMARY KEY(lane,kind,idx,k)) WITHOUT ROWID;
    CREATE INDEX active ON journal(lane,stamp,kind,idx);
    CREATE TABLE checkpoint(id INTEGER PRIMARY KEY,payload TEXT);
    CREATE TABLE timeline(payload TEXT);`);
  if (!options.readOnly)
    db.exec('CREATE TEMP TABLE issues(kind TEXT,idx INTEGER,k TEXT,PRIMARY KEY(kind,idx,k)) WITHOUT ROWID');

  let verifiedFiles=0;
  async function restore(base,config,states,ledger,receipt,digest) {
    if (!saved) return {previous:null,flagged:0};
    const verified=new Map();
    let previous=null;
    for (const [i,entry] of saved.ledger.entries()) {
      const frame=config.snapshots[i], hashes=[];
      for (const {name} of config.tables) {
        const file=frame.files[name];
        if (!verified.has(file)) verified.set(file,await fingerprint(base,file));
        hashes.push(verified.get(file));
      }
      if (entry!==receipt(previous,frame,hashes))
        throw Error('Checkpoint history mismatch at delivery '+(i+1)+'. Append a revision or rebuild with a new --state-dir.');
      previous=digest(entry);
      ledger.push(entry);
    }
    verifiedFiles=verified.size;
    for (const [lane,state] of saved.states) states.set(lane,state);
    return {previous,flagged:saved.flagged};
  }

  function save(states,ledger,flagged) {
    if (!persistent || options.readOnly) return;
    const lanes=[...states].map(([lane,s])=>[lane,{id:s.id,history:s.history,
      activeCount:s.activeCount,stamp:s.stamp,cleanSelf:s.cleanSelf}]);
    const payload=JSON.stringify({policy:options.policyHash,states:lanes,ledger,flagged,indexes:cache.capture()});
    db.prepare('INSERT OR REPLACE INTO checkpoint VALUES(1,?)').run(payload);
  }

  async function compare(base,policy,frame,peers,state) {
    const prior=peers.at(-1);
    // A later revision can displace an accepted version whose materialized
    // rows were advanced. Restore the original by digest, retaining its window.
    if (prior && prior.sample.some((f,i)=>!cache.live(i,f))) {
      prior.sample=await cache.load(base,policy,prior.frame,null);
      if (prior.sample.some((f,i)=>f.sha256!==prior.hashes[i])) throw Error('Reference CSV changed during replay');
    }
    let sparse;
    if (options.rowDelta) {
      const {sparseRows}=await import('./row-delta.mjs');
      if (prior) cache.reverse(policy,prior.sample);
      const stats={delivery:frame.date+'#'+frame.revision,mode:'full'};
      sparse=await sparseRows(db,cache,memory,base,policy,prior,frame,state,options.patch,fingerprint,stats);
      if (sparse) {
        delta.sparse_deliveries++;
        delta.changed_rows+=stats.changes.reduce((n,s)=>n+s.changed_rows,0);
        delta.checked_rows+=stats.checked_rows;
        delta.reused_rows+=stats.reused_rows;
      } else if (stats.reason==='cached') stats.mode='cached';
      else delta.fallbacks[stats.reason]=(delta.fallbacks[stats.reason]??0)+1;
      delta.last=stats;
    }
    const now=sparse?.now??await cache.load(base,policy,frame,prior), before=sparse?.before??prior?.sample??now;
    const stamp=frame.date+'#'+frame.revision;
    const plan={tables:policy.tables.map(t=>({...t,before:(prior?.frame??frame).files[t.name],
      after:frame.files[t.name]})),relationships:policy.relationships};
    db.exec('DELETE FROM issues');
    const samples=evidence();
    const details={moved_keys:0,blank_keys:0,duplicate_keys:0,
      disappeared_keys:0,all_keys_missing_groups:0,empty_groups:0};
    const hooks={
      files:[before,now],
      references(i) {
        db.exec(`INSERT INTO issues SELECT 'reference',${i},n.k FROM evaluation e
          JOIN nodes n ON e.child=n.id WHERE (e.result&128)!=0`);
      },
      identities(report) {
        if (report.tables.some(t=>t.conflict_count)) {
          db.exec("INSERT INTO issues SELECT 'conflict',t,k FROM nodes WHERE cls>=4");
          for (const r of db.prepare('SELECT cls,count(*) n FROM nodes WHERE cls>=4 GROUP BY cls').iterate())
            details[r.cls===4?'blank_keys':'duplicate_keys']+=r.n;
        }
        if (policy.identity!=='stable' || before[0].tab===now[0].tab) return;
        const b=before[0].tab,a=now[0].tab;
        if (report.tables[0].retained)
          details.moved_keys=db.prepare(`SELECT count(*) n FROM nodes n
            JOIN ${b} b ON b.id=n.oi JOIN ${a} a ON a.id=n.ni
            WHERE n.t=0 AND n.cls=3 AND b.grp<>a.grp`).get().n;
        if (report.tables[0].removed) {
          db.exec("INSERT INTO issues SELECT 'missing',-1,k FROM nodes WHERE t=0 AND cls=2");
          // A group with no surviving rows may also contain ambiguous keys.
          // Require every original row to be independently confirmed missing.
          const gaps=db.prepare(`WITH lost AS (
            SELECT b.grp,count(*) n FROM nodes n JOIN ${b} b ON b.id=n.oi
              WHERE n.t=0 AND n.cls=2 GROUP BY b.grp)
            SELECT coalesce(sum(l.n),0) k,coalesce(sum(l.n=v.n),0) g
            FROM lost l JOIN v${b} v USING(grp) LEFT JOIN v${a} a USING(grp)
            WHERE a.grp IS NULL`).get();
          details.disappeared_keys=gaps.k;
          details.all_keys_missing_groups=gaps.g;
        }
      }
    };

    let graph;
    // A previously clean self-comparison has neither conflicts nor broken
    // links. Its counts are reusable only for the exact same projection tuple.
    // Volume, unresolved watches and the incident ledger always run anew.
    // Rehydrated descriptors share immutable table IDs, not JS identities.
    const same=now.every((f,i)=>f.tab===before[i].tab);
    if (same && state.cleanSelf && state.cleanSelf.tabs.every((tab,i)=>tab===now[i].tab)) {
      const cached=state.cleanSelf.report;
      graph={...cached,tables:cached.tables.map((t,i)=>({...t,before_file:plan.tables[i].before,
        after_file:plan.tables[i].after}))};
    } else {
      const result=await traceIndexed(db,memory,plan,base,hooks);
      graph=result.report.report;
      if (sparse) sparse.complete(graph);
      if (same && result.report.ok)
        state.cleanSelf={tabs:now.map(f=>f.tab),report:graph};
    }
    db.exec('BEGIN');
    const volume=volumes(db,policy,peers,now[0],samples,details);
    const gaps=omissions(db,policy,before[0],now[0],samples);
    const unresolved=recheck(db,policy,state,now,samples);
    const changes=transitions(db,policy,state,stamp,volume,samples);
    db.exec('COMMIT');
    const ok=changes.active_count===0;
    const counts={...samples.counts,affected:graph.affected_roots??0,affected_pairs:graph.affected_count};
    const row={delivery:stamp,ok,rows:now[0].rows,volume,...gaps,...unresolved,...changes,
      tables:graph.tables,relationships:graph.relationships,affected:graph.roots,counts};
    row.examples_truncated=graph.examples_truncated || Object.entries(samples.counts).some(
      ([k,n])=>n>(k==='volume_drops'?volume.drops:row[k]).length);
    const rowClean=ok && graph.tables.every(t=>!t.conflict_count) && graph.relationships.every(
      r=>r.current_matched_links===graph.tables.find(t=>t.table===r.relationship.child).new_rows);
    return {...details,ok,row,rowClean,hashes:now.map(f=>f.sha256),sample:sparse?sparse.finish(ok):now};
  }

  function write(row) {
    db.prepare('INSERT INTO timeline VALUES(?)').run(JSON.stringify(row));
  }

  function emit(summary) {
    if (!persistent) return emitTimeline(db,summary);
    return {...summary,incremental:{
      reused_deliveries:prefix,computed_deliveries:summary.deliveries-prefix,
      verified_history_files:verifiedFiles,indexed_files:cache.indexedFiles(),
      ...(options.rowDelta?{row_delta:delta}:{})
    }};
  }
  return {compare,prune:cache.prune,write,emit,restore,save};
}

async function emitTimeline(db,summary) {
  // Publish only after the full input, history pins and all receipts pass.
  // Bound output buffering even when the consumer is a slow pipe.
  async function send(text) {
    if (!process.stdout.write(text)) await once(process.stdout,'drain');
  }
  const header={...summary,mode:'external',bounded_examples:true,sample_limit:sampleLimit};
  await send(JSON.stringify(header).slice(0,-1)+',"timeline":[');
  let first=true;
  for (const {payload} of db.prepare('SELECT payload FROM timeline ORDER BY rowid').iterate()) {
    await send((first?'':',')+payload);
    first=false;
  }
  await send(']}\n');
  return {exitCode:summary.ok?0:1};
}

export async function withDiskMonitor(options,run) {
  if (options.changes) {
    const {readChanges}=await import('./row-changes.mjs');
    options.patch=await readChanges(options.changes,options.expectChanges);
  }
  const execute=extra=>{
    const settings={...options,...extra};
    return withTraceDatabase(settings,(db,memory)=>run(makeMonitor(db,memory,settings)));
  };
  if (!options.stateDir) return execute({});
  const {withMonitorState}=await import('./monitor-state.mjs');
  return withMonitorState(options,execute,emitTimeline);
}
