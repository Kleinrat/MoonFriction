// Incremental trace on a closed subgraph. Never infer a new key from a
// physical position: positions identify edits, keys identify business rows.
import {realpath,stat} from 'node:fs/promises';
import path from 'node:path';
import {reusable_rows,row_change_limit} from '../_build/js/release/build/src/api/api.js';
import {traceProjection} from './trace-external.mjs';
import {diffBlocks} from './row-blocks.mjs';

class Rebuild extends Error {}

function tableSpec(policy,t) {
  const table=policy.tables[t];
  const refs=policy.relationships.map((rel,i)=>({rel,i})).filter(x=>x.rel.child===table.name);
  const fields=['k','lo','hi',...(t===0?['grp']:[]),...refs.map(x=>'q'+x.i)];
  return {table,refs,fields,groups:t===0?policy.groups:null};
}

function mutations(db,t,spec,relative,memory) {
  const {fields,table,groups,refs}=spec;
  const project=traceProjection(relative,table,refs,groups,memory);
  const def='(id INTEGER PRIMARY KEY,'+fields.join(',')+')';
  db.exec(`CREATE TEMP TABLE old${t}${def}; CREATE TEMP TABLE edit${t}${def};
    CREATE TEMP TABLE scope${t}(k TEXT PRIMARY KEY) WITHOUT ROWID;`);
  const save=name=>db.prepare(`INSERT INTO ${name}${t} VALUES(${fields.map(()=>'?').join(',')},?)`);
  const old=save('old'), current=save('edit');
  function write(stmt,id,r) {
    const f=project.fields(r.cells,r.lo,r.hi);
    stmt.run(id,f[0],r.lo,r.hi,...f.slice(1));
  }
  return {onHeader:project.onHeader,onChange(id,prior,after) {
    if (prior) write(old,id,prior);
    if (after) write(current,id,after);
  }};
}

// The accepted graph has unique keys and every reference resolves. Include
// both ends of every edited edge, then close over all *old* edges in both
// directions. Every new edge already has both endpoints in the seed. Thus no
// reference can cross from an unchecked row into the checked component.
function closeComponents(db,policy,prev,state) {
  const ids=new Map(policy.tables.map(({name},i)=>[name,i]));
  const edges=policy.relationships.map((e,i)=>({p:ids.get(e.parent),c:ids.get(e.child),i}));
  const max=Math.min(200000,Math.max(8192,Math.ceil(prev.reduce((n,f)=>n+f.rows,0)/2)));
  let size=0;
  function add(t,sql,...args) {
    const written=db.prepare(`INSERT OR IGNORE INTO scope${t} ${sql}`).run(...args).changes;
    size+=written;
    if (size>max) throw new Rebuild('large_component');
    return written;
  }
  for (const t of ids.values()) {
    add(t,`SELECT k FROM old${t} UNION ALL SELECT k FROM edit${t}`);
  }
  for (const {p,c,i} of edges) {
    add(p,`SELECT q${i} FROM old${c} UNION ALL SELECT q${i} FROM edit${c}`);
    if (state.activeCount) add(c,`SELECT k FROM journal WHERE lane=? AND stamp=?
      AND kind='reference' AND idx=?`,state.id,state.stamp,i);
  }
  for (let pass=0;pass<64;pass++) {
    const n=size;
    for (const {p,c,i} of edges) {
      const tab=prev[c].tab;
      add(p,`SELECT a.q${i} FROM scope${c} s CROSS JOIN ${tab} a ON a.k=s.k`);
      // With unique child keys there can be at most one source row per key.
      // Cap the expansion before materializing a very large star.
      add(c,`SELECT a.k FROM scope${p} s CROSS JOIN ${tab} a ON a.q${i}=s.k
        WHERE NOT EXISTS(SELECT 1 FROM scope${c} x WHERE x.k=a.k) LIMIT ${max-size+1}`);
    }
    if (size===n) return;
  }
  throw new Rebuild('deep_component');
}

function subset(db,base,t,fields) {
  const b='rb'+t,a='ra'+t;
  const schema='(id INTEGER PRIMARY KEY,'+fields.join(',')+')';
  const old=db.prepare(`SELECT x.id FROM old${t} x LEFT JOIN ${base} s ON s.id=x.id
    WHERE s.id IS NULL OR ${fields.map(k=>'s.'+k+' IS NOT x.'+k).join(' OR ')} LIMIT 1`).get();
  if (old) throw Error('Prior CSV projection does not match the stored index');
  db.exec(`CREATE TEMP TABLE ${b}${schema}; CREATE TEMP TABLE ${a}${schema};
    INSERT INTO ${b} SELECT r.* FROM scope${t} s CROSS JOIN ${base} r ON s.k=r.k;
    INSERT INTO ${a} SELECT * FROM ${b} WHERE id NOT IN (SELECT id FROM old${t});
    INSERT INTO ${a} SELECT * FROM edit${t};`);
  for (const tab of [a,b]) {
    db.exec(`CREATE INDEX ${tab}_k ON ${tab}(k);
      CREATE TEMP TABLE g${tab}(k TEXT PRIMARY KEY,c INTEGER,r INTEGER) WITHOUT ROWID;
      INSERT INTO g${tab} SELECT k,count(*),min(id) FROM ${tab} GROUP BY k;`);
  }
  return [b,a].map(tab=>db.prepare(`SELECT count(*) n FROM ${tab}`).get().n);
}

// Only groups intersecting the changed positions need counting. Earlier
// windows keep their own immutable group summaries for revisions and MAD.
function groupVersion(db,from,to) {
  if (from!==to) {
    db.exec(`CREATE TABLE v${to}(grp TEXT PRIMARY KEY,n INTEGER) WITHOUT ROWID;
      INSERT INTO v${to} SELECT * FROM v${from};
      INSERT INTO v${to} SELECT grp,sum(d) FROM (
        SELECT grp,1 d FROM edit0 UNION ALL SELECT grp,-1 FROM old0
      ) GROUP BY grp HAVING sum(d)<>0
      ON CONFLICT(grp) DO UPDATE SET n=n+excluded.n;
      DELETE FROM v${to} WHERE n=0;`);
  }
  db.exec(`CREATE TEMP VIEW vrb0 AS SELECT * FROM v${from};
    CREATE TEMP VIEW vra0 AS SELECT * FROM v${to}`);
}

// A successful row delta transfers the materialized index to its successor.
// If a same-day revision asks for a displaced projection, the cache reopens
// its pinned original file. No unaccepted rows enter a subsequent baseline.
function finalize(db,cache,accepted,prev,next) {
  db.exec('BEGIN; DROP VIEW vrb0; DROP VIEW vra0;');
  for (let t=0;t<next.length;t++) {
    const src=prev[t].tab, dest=next[t].tab;
    if (src!==dest) {
      // A verified producer patch can land on the exact contents of an
      // already indexed lane. Reuse that index without displacing its entry.
      const existing=accepted && cache.lookup(t,next[t]);
      if (existing) {
        if (!t) db.exec(`DROP TABLE v${dest}`);
        next[t]=existing;
      } else if (accepted) {
        db.exec(`DELETE FROM ${src} WHERE id IN (SELECT id FROM old${t});
          INSERT INTO ${src} SELECT * FROM edit${t};
          DELETE FROM g${src} WHERE k IN (SELECT k FROM old${t} UNION SELECT k FROM edit${t});
          INSERT INTO g${src} SELECT * FROM gra${t}
            WHERE k IN (SELECT k FROM old${t} UNION SELECT k FROM edit${t});
          ALTER TABLE ${src} RENAME TO ${dest}; ALTER TABLE g${src} RENAME TO g${dest};`);
        cache.transfer(t,prev[t],next[t]);
      } else if (!t) db.exec(`DROP TABLE v${dest}`);
    }
    for (const prefix of ['rb','ra','grb','gra','old','edit','scope'])
      db.exec(`DROP TABLE ${prefix}${t}`);
  }
  db.exec('COMMIT');
}

export async function sparseRows(db,cache,memory,base,policy,prior,frame,state,patch,fingerprint,stats) {
  if (!prior?.rowClean) {
    if (patch) throw Error('A trusted delta requires a fully matched, accepted baseline');
    stats.reason=prior?'uncertified_baseline':'initial';
    return null;
  }
  const prev=prior.sample, next=[], specs=[], changes=[];
  const count=policy.tables.length;
  for (let t=0;t<count;t++) {
    const spec=tableSpec(policy,t);
    specs.push(spec);
    const relative=frame.files[spec.table.name], original=prior.frame.files[spec.table.name];
    const sha=await fingerprint(base,relative);
    if (relative!==original && await fingerprint(base,original)!==prev[t].sha256)
      throw Error('Reference CSV changed during row comparison');
    if (relative===original && sha!==prev[t].sha256) throw Error('Reference CSV changed during row comparison');
    if (sha===prev[t].sha256) { next.push(prev[t]); continue; }
    changes.push(t);
    next.push({tab:cache.reserve(),sha256:sha,path:relative});
  }
  if (patch && changes.length!==1) throw Error('Expected exactly one changed CSV per producer change set');
  if (!changes.length || (!patch && changes.some(t=>cache.has(t,next[t])))) {
    stats.reason='cached';
    return null;
  }
  db.exec('SAVEPOINT row_candidate');
  try {
    const summaries=[];
    for (let t=0;t<count;t++) {
      const relative=frame.files[specs[t].table.name];
      const emit=mutations(db,t,specs[t],relative,memory);
      if (prev[t]===next[t]) continue;
      const after=await realpath(path.resolve(base,relative));
      const before=await realpath(path.resolve(base,prior.frame.files[specs[t].table.name]));
      for (const file of [before,after]) {
        const rel=path.relative(base,file);
        if (rel==='..'||rel.startsWith('..'+path.sep)||path.isAbsolute(rel)) throw Error('Row source escapes plan');
      }
      let summary;
      if (patch) {
        summary=patch.summary;
        emit.onHeader(patch.header);
        for (const e of patch.changes) emit.onChange(e.id,e.before,e.after);
      } else {
        summary=await diffBlocks(before,after,{...emit,memoryMiB:Math.max(1,Math.floor(memory/4)),
          oldRows:prev[t].rows,maximumChanges:row_change_limit(prev[t].rows)});
        if (summary.fallback) throw new Rebuild(summary.fallback);
      }
      if (summary.before_sha256!==prev[t].sha256 || summary.after_sha256!==next[t].sha256 ||
          summary.old_rows!==prev[t].rows) throw Error('Row changes do not match the input fingerprints');
      next[t].rows=summary.new_rows;
      next[t].bytes=(await stat(after)).size;
      summaries.push({table:specs[t].table.name,...summary});
    }
    closeComponents(db,policy,prev,state);
    const reused=specs.map(({fields},t)=>{
      const [b,a]=subset(db,prev[t].tab,t,fields);
      const n=reusable_rows(prev[t].rows,next[t].rows,b,a,true);
      if (n<0) throw Error('Row coverage mismatch');
      return n;
    });
    groupVersion(db,prev[0].tab,next[0].tab);
    db.exec('RELEASE row_candidate');
    stats.mode=patch?'producer':'sparse';
    stats.changes=summaries;
    stats.reused_rows=reused.reduce((a,b)=>a+b,0);
    stats.checked_rows=next.reduce((n,t)=>n+t.rows,0)-stats.reused_rows;
    return {
      before:prev.map((f,i)=>({...f,tab:'rb'+i})),
      now:next.map((f,i)=>({...f,tab:'ra'+i})),
      complete(graph) {
        for (const [i,t] of graph.tables.entries()) t.retained+=reused[i];
        for (const r of graph.relationships) {
          const t=policy.tables.findIndex(x=>x.name===r.relationship.child);
          r.current_matched_links+=reused[t];
        }
      },
      finish(ok) { finalize(db,cache,ok,prev,next); return next; }
    };
  } catch(e) {
    db.exec('ROLLBACK TO row_candidate; RELEASE row_candidate');
    if (!(e instanceof Rebuild)) throw e;
    if (patch) throw Error('Producer delta requires a full replay: '+e.message);
    stats.reason=e.message;
    return null;
  }
}
