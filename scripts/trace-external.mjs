// SQLite supplies disk joins, counts and breadth-first frontier storage. MoonBit
// classifies identity and reference evidence using the same rules as RAM trace.
import {mkdtempSync, rmSync} from 'node:fs';
import {realpath, stat} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {scanCsv} from './disk-csv.mjs';
import {trace_disk_identity, trace_disk_relation} from '../_build/js/release/build/src/api/api.js';

const sampleLimit = 50;
const spanLimit = 20;
const pathLimit = 20;
const byteLimit = 2 * 1024 * 1024;
export const reasons = [null, 'restored', 'source_removed', 'ambiguous_target', 'empty_reference',
  'already_missing', 'source_added', 'target_removed', 'reference_changed'];
const defaultRaw = (t, side) => (side ? 'a' : 'b') + t;
const keyToken = cells => (cells.includes('') ? '0' : '1') + JSON.stringify(cells);
export const keyValue = value => value == null ? undefined : JSON.parse(value.slice(1));
export const stateLabel = n => n === -2 ? 'absent' : n === -1 ? 'empty' : n === 0 ? 'missing' : n === 1 ? 'matched' : 'ambiguous';
const lines = row => row ? [row.lo, row.hi] : undefined;
const bounded = row => row && row.c === 1 ? [[row.lo, row.hi]] : [];
export const sqlState = (ref, count) => `CASE WHEN ${ref} IS NULL THEN -2 WHEN substr(${ref},1,1)='0' THEN -1 ELSE min(2,coalesce(${count},0)) END`;

export function traceExternal(plan, base, options) {
  return withTraceDatabase(options,(db, memory) => traceIndexed(db, memory, plan, base));
}

// A stateful monitor supplies a private working copy or an immutable reader.
// Scratch tables never survive the invocation; only named projections do.
export async function withTraceDatabase(options, use) {
  const {DatabaseSync} = await import('node:sqlite').catch(() => {
    throw Error('External CSV trace requires Node.js 24 with node:sqlite');
  });
  const location = mkdtempSync(path.join(options.tempDir || tmpdir(), 'mf-trace-'));
  const previousTmp = process.env.SQLITE_TMPDIR;
  process.env.SQLITE_TMPDIR = location;
  const memory = options.memoryMiB || 4;
  let db;
  try {
    db = new DatabaseSync(options.databasePath ?? path.join(location, 'trace.sqlite'),
      {readOnly: !!options.readOnly});
    if (options.readOnly) return await use(db, memory, location);
    if (options.databasePath) db.exec('PRAGMA auto_vacuum=FULL');
    db.exec(`PRAGMA temp_store=FILE; PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
      PRAGMA cache_size=-${Math.max(512, Math.floor(memory*512))};
      PRAGMA temp.cache_size=-${Math.max(512, Math.floor(memory*512))};
      PRAGMA mmap_size=0; PRAGMA cache_spill=ON; PRAGMA automatic_index=OFF;`);
    // Node's SQLite callbacks can retain native argument handles until the
    // statement finishes. Evaluate the two finite MoonBit classifiers once
    // (18 and 500 states), then use indexed lookups even on very large joins.
    // A missing state must fail the NOT NULL insert, never drop a source row.
    db.exec(`CREATE TEMP TABLE identities(blank INTEGER,oc INTEGER,nc INTEGER,cls INTEGER,
        PRIMARY KEY(blank,oc,nc)) WITHOUT ROWID;
      CREATE TEMP TABLE classifications(bs INTEGER,ns INTEGER,same INTEGER,prior INTEGER,conflict INTEGER,result INTEGER,
        PRIMARY KEY(bs,ns,same,prior,conflict)) WITHOUT ROWID; BEGIN;`);
    const identity=db.prepare('INSERT INTO identities VALUES(?,?,?,?)');
    const classify=db.prepare('INSERT INTO classifications VALUES(?,?,?,?,?,?)');
    const bits=[0,1], counts=[0,1,2], states=[-2,-1,...counts];
    for(const blank of bits) for(const old of counts) for(const current of counts) {
      identity.run(blank,old,current,trace_disk_identity(Boolean(blank),old,current));
    }
    for(const old of states) for(const current of states) for(const same of bits) {
      for(const prior of states) for(const conflict of bits) {
        classify.run(old,current,same,prior,conflict,
          trace_disk_relation(old,current,Boolean(same),prior,Boolean(conflict)));
      }
    }
    db.exec('COMMIT;');
    return await use(db, memory, location);
  } finally {
    try { if(db) db.close(); } finally {
      if(previousTmp===undefined) delete process.env.SQLITE_TMPDIR;
      else process.env.SQLITE_TMPDIR=previousTmp;
      rmSync(location,{recursive:true,force:true});
    }
  }
}

// Keep the full and incremental projection codec identical, including the
// cumulative byte limit for keys repeated across several relationships.
export function traceProjection(relative, table, refs, groups, memory) {
  const projectionLimit = memory * 1048576;
  const sets = [table.keys,...(groups?[groups]:[]),...refs.map(r=>r.rel.references)];
  let positions;
  return {
    columns: [...new Set(sets.flat())],
    onHeader(header) {
      positions = sets.map(columns =>
        columns.map(name=>{
          const col = header.indexOf(name);
          if (col===-1) throw Error(relative+': unknown column '+name);
          return col;
        }));
    },
    fields(cells,lo,hi) {
      if (lo<2 || hi<lo || hi>2147483647) throw Error('CSV exceeds the 32-bit physical line limit');
      // Array JSON plus an explicit blank marker is injective across
      // arbitrary compound values, including tabs, quotes, NUL and commas.
      // A long field can occur in many overlapping reference tuples.
      // Charge each encoded token before materializing the next one.
      let bytes = 0;
      const fields = positions.map(cols=>{
        const token=keyToken(cols.map(j=>cells[j]));
        bytes+=Buffer.byteLength(token);
        if (bytes>projectionLimit) throw Error('CSV trace key and references exceed --memory-mib at line '+lo);
        return token;
      });
      if (groups && fields[1][0]==='0') throw Error(relative+': empty grouping column at line '+lo);
      return fields;
    }
  };
}

export async function indexTraceFile(db, tab, base, relative, table, refs, memory, groups) {
  const file = await realpath(path.resolve(base,relative));
  const resolved = path.relative(base,file);
  if (resolved === '..' || resolved.startsWith('..'+path.sep) || path.isAbsolute(resolved)) {
    throw Error('CSV escapes plan directory: ' + relative);
  }
  if (!(await stat(file)).isFile()) throw Error('Expected a regular CSV file: '+relative);
  db.exec(`CREATE TABLE ${tab}(id INTEGER PRIMARY KEY,k TEXT, lo INTEGER, hi INTEGER${groups?',grp TEXT':''}${refs.map(r=>',q'+r.i+' TEXT').join('')}); BEGIN;`);
  const save = db.prepare(`INSERT INTO ${tab} VALUES (NULL,${Array(3+refs.length+(groups?1:0)).fill('?').join(',')})`);
  const project = traceProjection(relative,table,refs,groups,memory);
  const scanned = await scanCsv(file,{
    memoryMiB:Math.max(1,Math.floor(memory/4)),
    columns:project.columns,
    onHeader:project.onHeader,
    onRow(cells,lo,hi) {
      const fields=project.fields(cells,lo,hi);
      save.run(fields[0],lo,hi,...fields.slice(1));
    },
  });
  db.exec(`COMMIT; CREATE INDEX ${tab}_k ON ${tab}(k);`);
  // Group by a sorted on-disk index, retaining physical multiplicities
  // and a rowid which is only dereferenced for a uniquely paired row.
  db.exec(`CREATE TABLE g${tab}(k TEXT PRIMARY KEY,c INTEGER,r INTEGER) WITHOUT ROWID;
    INSERT INTO g${tab} SELECT k,count(*),min(rowid) FROM ${tab} GROUP BY k;`);
  return {tab,path:relative,...scanned};
}

// The monitor consumes the full indexed evidence before sample caps. Never
// reconstruct an incident set by reading the bounded report.
export async function traceIndexed(db, memory, plan, base, monitor) {
    const raw = monitor ? (t, side) => monitor.files[side][t].tab : defaultRaw;
  const names = new Map(plan.tables.map((t,i) => [t.name,i]));
  const relations = plan.relationships.map((rel,i) => ({rel, i, parent:names.get(rel.parent), child:names.get(rel.child)}));
  const incoming = plan.tables.map((_,t) => relations.filter(r=>r.child===t));
  const report = {mode:'external', bounded_examples:true,
    sample_limits:{per_collection:sampleLimit, conflict_spans_per_snapshot:spanLimit,
      max_sample_hops:pathLimit, total_example_bytes:byteLimit},
    examples_truncated:false, tables:[], relationships:[], roots:[], roots_count:0};
  let remainingBytes = byteLimit;
  function addExample(list, value) {
    const bytes = Buffer.byteLength(JSON.stringify(value));
    if (list.length >= sampleLimit || bytes > remainingBytes) {
      report.examples_truncated = true;
      return false;
    }
    remainingBytes -= bytes;
    list.push(value);
    return true;
  }
  const q = sql => db.prepare(sql);
  const get = (sql,...args) => q(sql).get(...args);
  db.exec(`CREATE TEMP TABLE nodes(id INTEGER PRIMARY KEY, t INTEGER, k TEXT,
    oc INTEGER, nc INTEGER, oi INTEGER, ni INTEGER, cls INTEGER NOT NULL);
    CREATE TEMP TABLE direct(parent INTEGER, child INTEGER, rel INTEGER);
    CREATE TEMP TABLE current(parent INTEGER, child INTEGER, rel INTEGER);`);
  for (let t=0; t<plan.tables.length; t++) {
    const table = plan.tables[t];
    const refs = incoming[t];
    const files = [];
    for (let side=0; side<2; side++) {
      const relative = side ? table.after : table.before;
      files.push(monitor ? monitor.files[side][t] :
        await indexTraceFile(db,raw(t,side),base,relative,table,refs,memory));
    }
    const b = 'g'+raw(t,0), a = 'g'+raw(t,1);
    if (b===a) {
      db.exec(`INSERT INTO nodes(t,k,oc,nc,oi,ni,cls)
        SELECT ${t},k,c,c,r,r,(SELECT cls FROM identities WHERE (blank,oc,nc)=(substr(k,1,1)='0',min(c,2),min(c,2))) FROM ${b}`);
    } else db.exec(`INSERT INTO nodes(t,k,oc,nc,oi,ni,cls)
      SELECT ${t},b.k,b.c,coalesce(a.c,0),b.r,a.r,(SELECT cls FROM identities
        WHERE (blank,oc,nc)=(substr(b.k,1,1)='0',min(b.c,2),min(coalesce(a.c,0),2)))
      FROM ${b} b LEFT JOIN ${a} a USING(k)
      UNION ALL
      SELECT ${t},a.k,0,a.c,NULL,a.r,(SELECT cls FROM identities
        WHERE (blank,oc,nc)=(substr(a.k,1,1)='0',0,min(a.c,2)))
      FROM ${a} a LEFT JOIN ${b} b USING(k) WHERE b.k IS NULL;`);
    if (!monitor) db.exec(`DROP TABLE ${b}; DROP TABLE ${a};`);
    const sums = {added:0, removed:0, retained:0, conflict_count:0};
    // Current table is the tail of nodes; use its primary-key range.
    const hi = get('SELECT coalesce(max(id),0) n FROM nodes').n;
    const lo = t===0 ? 0 : report.tables[t-1]._end;
    for (const row of q('SELECT cls,count(*) n FROM nodes WHERE id>? AND id<=? GROUP BY cls').iterate(lo,hi)) {
      if (row.cls===1) sums.added=row.n;
      else if (row.cls===2) sums.removed=row.n;
      else if (row.cls===3) sums.retained=row.n;
      else sums.conflict_count+=row.n;
    }
    const tr = {table:table.name,before_file:table.before,after_file:table.after,keys:table.keys,
      old_rows:files[0].rows,new_rows:files[1].rows,...sums,conflicts:[],
      direct_affected_rows:0,potential_affected_rows:0, _end:hi,_start:lo};
    for (const row of q('SELECT k,oc,nc,cls FROM nodes WHERE id>? AND id<=? AND cls>=4 LIMIT ?').iterate(lo,hi,sampleLimit)) {
      const old_lines=q(`SELECT lo,hi FROM ${raw(t,0)} WHERE k=? ORDER BY rowid LIMIT ?`).all(row.k,spanLimit).map(lines);
      const new_lines=q(`SELECT lo,hi FROM ${raw(t,1)} WHERE k=? ORDER BY rowid LIMIT ?`).all(row.k,spanLimit).map(lines);
      const item={key:keyValue(row.k),reason:row.cls===4?'empty_key':'duplicate_key',old_lines,new_lines,
        old_count:row.oc,new_count:row.nc};
      if (old_lines.length<row.oc || new_lines.length<row.nc) {item.lines_truncated=true; report.examples_truncated=true;}
      if (!addExample(tr.conflicts,item)) break;
    }
    if (tr.conflicts.length<tr.conflict_count) report.examples_truncated=true;
    report.roots_count+=sums.removed;
    report.tables.push(tr);
  }
  db.exec('CREATE UNIQUE INDEX nodes_key ON nodes(t,k);');
  let bad = report.tables.some(t=>t.conflict_count>0);
  for (const {rel,i,parent,child} of relations) {
    const b=raw(child,0), a=raw(child,1), col='q'+i;
    const start=report.tables[child]._start, end=report.tables[child]._end;
    const from = `FROM nodes c LEFT JOIN ${b} b ON b.rowid=c.oi
      LEFT JOIN ${a} a ON a.rowid=c.ni
      LEFT JOIN nodes op ON op.t=${parent} AND op.k=b.${col}
      LEFT JOIN nodes np ON np.t=${parent} AND np.k=a.${col}`;
    const before = sqlState('b.'+col,'op.oc');
    const after = sqlState('a.'+col,'np.nc');
    const prior = sqlState('a.'+col,'np.oc');
    const where = `WHERE c.id>${start} AND c.id<=${end} AND c.cls<=3`;
    db.exec(`CREATE TEMP TABLE evaluation(child INTEGER,parent INTEGER,result INTEGER NOT NULL);
      INSERT INTO evaluation SELECT c.id,np.id,
        (SELECT result FROM classifications WHERE (bs,ns,same,prior,conflict)=
          (${before},${after},b.${col} IS a.${col},${prior},coalesce(np.cls>=4,0)))
      ${from} ${where};`);
    const findings = [], finding_counts = {};
    const rr={relationship:rel,findings,finding_count:0,finding_counts,
      current_matched_links:0,excluded_conflicted_links:get(
        'SELECT coalesce(sum(nc),0) n FROM nodes WHERE id>? AND id<=? AND cls>=4',start,end).n};
    for (const {result,n} of q('SELECT result,count(*) n FROM evaluation GROUP BY result').iterate()) {
      const reason=result&15;
      if (reason) {
        if(!reasons[reason]) throw Error('Unrecognized MoonBit reference classification');
        rr.finding_count+=n; finding_counts[reasons[reason]]=(finding_counts[reasons[reason]]||0)+n;
      }
      if (result&16) rr.current_matched_links+=n;
      if (result&32) rr.excluded_conflicted_links+=n;
      if (result&128) bad=true;
    }
    if (monitor) {
      // Only unresolved references appear in the monitor timeline.
      rr.unresolved_count=get('SELECT count(*) n FROM evaluation WHERE (result&128)!=0').n;
      if (rr.unresolved_count) monitor.references(i);
    }
    const selected = q(`SELECT child,result FROM evaluation WHERE (result&${monitor?128:15})!=0 LIMIT ?`).all(sampleLimit);
    const oldParent=q(`SELECT lo,hi FROM ${raw(parent,0)} WHERE rowid=?`);
    const newParent=q(`SELECT lo,hi FROM ${raw(parent,1)} WHERE rowid=?`);
    const detail=q(`SELECT c.k,b.${col} oldref,a.${col} newref,b.lo blo,b.hi bhi,a.lo alo,a.hi ahi,
      ${before} bs,${after} ns,op.oi opi,np.ni npi ${from} WHERE c.id=?`);
    for (const {child:cid,result} of selected) {
      const d=detail.get(cid);
      const f={key:keyValue(d.k),reason:reasons[result&15],old_reference:keyValue(d.oldref),new_reference:keyValue(d.newref),
        old_child_lines:d.blo===null?undefined:[d.blo,d.bhi],new_child_lines:d.alo===null?undefined:[d.alo,d.ahi],
        old_parent_lines:d.bs===1?[lines(oldParent.get(d.opi))]:[],
        new_parent_lines:d.ns===1?[lines(newParent.get(d.npi))]:[],
        old_status:stateLabel(d.bs),new_status:stateLabel(d.ns)};
      if(!addExample(findings,f)) break;
    }
    if(findings.length<(rr.unresolved_count??rr.finding_count)) report.examples_truncated=true;
    if (report.roots_count) {
      db.exec(`INSERT INTO direct SELECT parent,child,${i} FROM evaluation WHERE (result&64)!=0;
        INSERT INTO current SELECT parent,child,${i} FROM evaluation WHERE (result&16)!=0;`);
    }
    db.exec('DROP TABLE evaluation;');
    report.relationships.push(rr);
  }
  if(report.roots_count) {
    // All removed identities have no current row, so they cannot appear again
    // as a child. The visited key (root,node) deduplicates loops and diamonds.
    db.exec(`CREATE INDEX current_parent ON current(parent);
      CREATE TEMP TABLE visited(root INTEGER,node INTEGER,prev INTEGER,rel INTEGER,depth INTEGER,
        PRIMARY KEY(root,node)) WITHOUT ROWID;
      CREATE TEMP TABLE frontier(root INTEGER,node INTEGER,prev INTEGER,rel INTEGER,
        PRIMARY KEY(root,node)) WITHOUT ROWID;
      CREATE TEMP TABLE following(root INTEGER,node INTEGER,prev INTEGER,rel INTEGER,
        PRIMARY KEY(root,node)) WITHOUT ROWID;
      INSERT OR IGNORE INTO frontier SELECT parent,child,parent,rel FROM direct;
      INSERT INTO visited SELECT root,node,prev,rel,1 FROM frontier;`);
    // Alternate the two frontiers. Reusing the prepared statements avoids
    // rebuilding the schema and query plans three times per hop on long chains.
    function advance(source, target) {
      const next=q(`INSERT OR IGNORE INTO ${target}
        SELECT f.root,e.child,f.node,e.rel FROM ${source} f JOIN current e ON e.parent=f.node
        LEFT JOIN visited v ON v.root=f.root AND v.node=e.child WHERE v.node IS NULL`);
      const visit=q(`INSERT INTO visited SELECT root,node,prev,rel,? FROM ${target}`);
      const clear=q(`DELETE FROM ${source}`);
      return depth => {
        if (!next.run().changes) return false;
        visit.run(depth);
        clear.run();
        return true;
      };
    }
    const steps=[advance('frontier','following'),advance('following','frontier')];
    db.exec('BEGIN;');
    let depth=2;
    while (steps[depth%2](depth)) depth++;
    db.exec('COMMIT;');
    for(const row of q(`SELECT n.t, v.depth=1 immediate, count(DISTINCT v.node) n
      FROM visited v JOIN nodes n ON n.id=v.node GROUP BY n.t, immediate`).iterate()) {
      report.tables[row.t][row.immediate?'direct_affected_rows':'potential_affected_rows']=row.n;
    }
    report.affected_count=get('SELECT count(*) n FROM visited').n;
    const history = q('SELECT prev,rel,depth FROM visited WHERE root=? AND node=?');
    const readNode = q('SELECT t,k,oi,ni FROM nodes WHERE id=?');
    // Only bounded sample reconstruction uses individual point queries.
    function record(id) {
      const v = readNode.get(id), t = plan.tables[v.t];
      return {table:t.name,key:keyValue(v.k),before_file:t.before,after_file:t.after,
        old_lines:v.oi===null?undefined:lines(get(`SELECT lo,hi FROM ${raw(v.t,0)} WHERE rowid=?`,v.oi)),
        new_lines:v.ni===null?undefined:lines(get(`SELECT lo,hi FROM ${raw(v.t,1)} WHERE rowid=?`,v.ni))};
    }
    // Exact counts and witness paths for selected roots use indexed ranges.
    const roots = [];
    if (monitor) report.affected_roots=get('SELECT count(DISTINCT root) n FROM visited').n;
    const selectedRoots=monitor ? 'SELECT DISTINCT root AS id FROM visited ORDER BY root LIMIT ?' :
      'SELECT id FROM nodes WHERE cls=2 ORDER BY id LIMIT ?';
    for (const row of q(selectedRoots).iterate(sampleLimit)) roots.push(row.id);
    for (const root of roots) {
      const count = get('SELECT count(*) n,coalesce(sum(depth=1),0) direct FROM visited WHERE root=?',root);
      const rr={root:record(root),affected:[],affected_count:count.n,direct_count:count.direct,potential_count:count.n-count.direct};
      let allowance=remainingBytes-Buffer.byteLength(JSON.stringify(rr));
      for (const {node,depth} of q(`SELECT node,depth FROM visited WHERE root=? AND depth<=? ORDER BY depth,rel,node LIMIT ?`).iterate(root,pathLimit,sampleLimit)) {
        if (allowance<=0) break;
        const target=record(node), witness=[];
        let cost=Buffer.byteLength(JSON.stringify(target));
        let cursor=node;
        while(cursor!==root && cost<=allowance) {
          const arrival=history.get(root,cursor);
          const step={record:cursor===node?target:record(cursor),relationship_index:arrival.rel};
          cost+=Buffer.byteLength(JSON.stringify(step));
          if(cost>allowance) break;
          witness.push(step);
          cursor=arrival.prev;
        }
        if(cursor!==root) break;
        witness.push({record:rr.root});
        const event={kind:depth===1?'direct_broken':'potential_downstream',hops:depth,target,path:witness.reverse()};
        const bytes=Buffer.byteLength(JSON.stringify(event))+1;
        if(bytes>allowance) break;
        allowance-=bytes;
        rr.affected.push(event);
      }
      if(rr.affected.length<rr.affected_count) report.examples_truncated=true;
      // Large repeated path records can exhaust the global example budget.
      while(rr.affected.length && Buffer.byteLength(JSON.stringify(rr))>remainingBytes) {
        rr.affected.pop(); report.examples_truncated=true;
      }
      if(!addExample(report.roots,rr)) break;
    }
  } else report.affected_count=0;
  if(report.roots.length<(report.affected_roots??report.roots_count)) report.examples_truncated=true;
  for(const t of report.tables) {
    delete t._start; delete t._end;
  }
  if (monitor) {
    monitor.identities(report);
    db.exec('DROP TABLE nodes; DROP TABLE direct; DROP TABLE current; DROP TABLE IF EXISTS visited; DROP TABLE IF EXISTS frontier; DROP TABLE IF EXISTS following;');
  }
  return {report:{ok:!bad,complete:true,report},exitCode:bad?1:0};
}
