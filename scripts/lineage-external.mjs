// Disk-backed field graph. CSV framing, identity, reference and copy decisions
// come from MoonBit. SQL stores projections and the predecessor forest, not paths.
import {closeSync, fsyncSync, linkSync, mkdtempSync, openSync, rmSync, writeSync} from 'node:fs';
import {realpath} from 'node:fs/promises';
import path from 'node:path';
import {parseArgs} from 'node:util';
import {lineage_copy_status} from '../_build/js/release/build/src/api/api.js';
import {scanCsv} from './disk-csv.mjs';
import {withTraceDatabase, traceProjection, reasons, stateLabel, sqlState, keyValue} from './trace-external.mjs';

const kinds = [null, 'introduced', 'preexisting', 'unpaired'];
const snapshot = (t, side) => (side ? 'a' : 'b') + t;
const limit = 25_000_000;
const pathLimit = 128;
const byteLimit = 4 * 1024 * 1024;
const spanLimit = 20;

export function lineageOptions(options) {
  const {values, positionals} = parseArgs({args:options.args, allowPositionals:true,
    options:Object.fromEntries(['events','max-examples','state-dir','changes','expect-changes'].map(k=>
      [k,{type:'string',multiple:true}]))});
  for (const [name, items] of Object.entries(values))
    if (items.length !== 1 || !items[0]) throw Error('Expected one value for --'+name);
  const cap = values['max-examples']?.[0] ?? '50';
  if (!/^(0|[1-9][0-9]{0,3})$/.test(cap) || +cap>5000) throw Error('Expected --max-examples 0 to 5000');
  const stateDir=values['state-dir']?.[0], changes=values.changes?.[0], expected=values['expect-changes']?.[0];
  if ((changes || expected) && (!stateDir || !changes || !/^[0-9a-f]{64}$/.test(expected??'')))
    throw Error('Provide --state-dir DIR --changes FILE --expect-changes SHA256 together');
  return {...options,args:positionals,cap:+cap,events:values.events?.[0],stateDir,changes,expected};
}

function compile(plan) {
  const tables=plan.tables.map((table,t)=>({table,t,refs:[],fields:[]}));
  const names=new Map(tables.map(s=>[s.table.name,s]));
  const relations=plan.relationships.map((rel,i)=>{
    const spec={rel,i,parent:names.get(rel.parent),child:names.get(rel.child),maps:[]};
    spec.child.refs.push(spec);
    return spec;
  });
  function field(s,key) {
    if (!s.fields.includes(key)) s.fields.push(key);
    return s.fields.indexOf(key);
  }
  const maps=plan.mappings.map((mapping,m)=>{
    const r=relations[mapping.relationship_index];
    const spec={mapping,m,r,f:field(r.parent,mapping.source),g:field(r.child,mapping.target)};
    r.maps.push(spec);
    return spec;
  });
  for (const {refs,fields} of tables) {
    if (4+refs.length+fields.length>2000) throw Error('External lineage needs at most 1996 projected fields and references per table');
  }
  return {tables,relations,maps};
}

async function sourceFile(base, name) {
  const file=await realpath(path.resolve(base,name));
  const rel=path.relative(base,file);
  if (rel==='..' || rel.startsWith('..'+path.sep) || path.isAbsolute(rel))
    throw Error('CSV escapes plan directory: '+name);
  return file;
}

function projection(spec, relative, memory) {
  const {fields,refs,table}=spec;
  const keys=traceProjection(relative,table,refs,null,memory);
  let indexes;
  return {
    columns:[...new Set([...keys.columns,...fields])],
    onHeader(names) {
      if (names.length>4096) throw Error('CSV lineage exceeds the 4096 column limit');
      keys.onHeader(names);
      indexes=fields.map(k=>{
        const n=names.indexOf(k);
        if (n<0) throw Error('Expected mapped field in both versions: '+k);
        return n;
      });
    },
    values(cells,lo,hi) {
      const fields=keys.fields(cells,lo,hi);
      // Quoted JSON strings preserve embedded NUL on SQLite text round trips.
      return [fields[0],lo,hi,...fields.slice(1),...indexes.map(i=>JSON.stringify(cells[i]))];
    }
  };
}

function init(db, graph) {
  db.exec(`CREATE TEMP TABLE copy_rules(paired,was_same,is_same,kind INTEGER NOT NULL,
      PRIMARY KEY(paired,was_same,is_same)) WITHOUT ROWID;
    CREATE TEMP TABLE maps(m INTEGER PRIMARY KEY,i,f,g);
    CREATE INDEX maps_ref ON maps(i,f);
    BEGIN;`);
  const rule=db.prepare('INSERT INTO copy_rules VALUES(?,?,?,?)');
  for (const a of [0,1]) for (const b of [0,1]) for (const c of [0,1])
    rule.run(a,b,c,lineage_copy_status(true,!!a,!!b,!!c));
  const add=db.prepare('INSERT INTO maps VALUES(?,?,?,?)');
  for (const {m,r,f,g} of graph.maps) add.run(m,r.i,f,g);
  db.exec('COMMIT;');
}

async function load(db,graph,base,memory) {
  const files=[];
  db.exec(`CREATE TABLE nodes(id INTEGER PRIMARY KEY,t INTEGER,k TEXT,oc INTEGER,nc INTEGER,
      oi INTEGER,ni INTEGER,cls INTEGER NOT NULL);
    CREATE TABLE links(i INTEGER,c INTEGER,p INTEGER,result INTEGER NOT NULL,stable INTEGER);
    CREATE TABLE issues(m INTEGER,c INTEGER,p INTEGER,kind INTEGER NOT NULL,PRIMARY KEY(m,c)) WITHOUT ROWID;
    CREATE TABLE roots(id INTEGER,f INTEGER,changed INTEGER,PRIMARY KEY(id,f)) WITHOUT ROWID;
    CREATE TABLE visited(root INTEGER,sf INTEGER,id INTEGER,f INTEGER,prev INTEGER,pf INTEGER,
      m INTEGER,stable INTEGER,hops INTEGER,direct INTEGER,PRIMARY KEY(root,sf,id,f)) WITHOUT ROWID;`);
  for (const spec of graph.tables) {
    const {table,t,refs,fields}=spec;
    const versions=[];
    for (const side of [0,1]) {
      const tab=snapshot(t,side), relative=side ? table.after : table.before;
      const file=await sourceFile(base,relative);
      const extra=[...refs.map(({i})=>'q'+i),...fields.map((_,j)=>'v'+j)];
      db.exec(`CREATE TABLE ${tab}(id INTEGER PRIMARY KEY,k TEXT,lo INTEGER,hi INTEGER${extra.map(k=>','+k+' TEXT').join('')}); BEGIN;`);
      const add=db.prepare(`INSERT INTO ${tab} VALUES(NULL,${Array(3+extra.length).fill('?').join(',')})`);
      const project=projection(spec,relative,memory);
      const stamp=await scanCsv(file,{memoryMiB:memory,columns:project.columns,onHeader:project.onHeader,
        onRow:(cells,lo,hi)=>add.run(...project.values(cells,lo,hi))});
      versions.push(stamp);
      db.exec(`COMMIT; CREATE INDEX ${tab}_key ON ${tab}(k);
        CREATE TEMP TABLE g${tab}(k TEXT PRIMARY KEY,n INTEGER,r INTEGER) WITHOUT ROWID;
        INSERT INTO g${tab} SELECT k,count(*),min(id) FROM ${tab} GROUP BY k;`);
    }
    files.push(versions);
    db.exec(`INSERT INTO nodes(t,k,oc,nc,oi,ni,cls)
      SELECT ${t},b.k,b.n,coalesce(a.n,0),b.r,a.r,
        (SELECT cls FROM identities WHERE (blank,oc,nc)=(substr(b.k,1,1)='0',min(2,b.n),min(2,coalesce(a.n,0))))
        FROM gb${t} b LEFT JOIN ga${t} a USING(k)
      UNION ALL SELECT ${t},a.k,0,a.n,NULL,a.r,
        (SELECT cls FROM identities WHERE (blank,oc,nc)=(substr(a.k,1,1)='0',0,min(2,a.n)))
        FROM ga${t} a LEFT JOIN gb${t} b USING(k) WHERE b.k IS NULL;
      DROP TABLE gb${t}; DROP TABLE ga${t};`);
  }
  db.exec('CREATE UNIQUE INDEX node_key ON nodes(t,k); CREATE INDEX node_class ON nodes(t,cls);');
  return files;
}

function changed(db,{t,fields},source='nodes n') {
  for (let f=0;f<fields.length;f++)
    db.exec(`INSERT INTO roots SELECT n.id,${f},1 FROM ${source}
      CROSS JOIN b${t} b ON b.id=n.oi CROSS JOIN a${t} a ON a.id=n.ni
      WHERE n.t=${t} AND n.cls=3 AND b.v${f}<>a.v${f}`);
}

function joinSql({parent:{t:p},child:{t:t},i}) {
  const ref='q'+i;
  const old='b.'+ref, now='a.'+ref;
  const before=sqlState(old,'op.oc'),after=sqlState(now,'np.nc'),prior=sqlState(now,'np.oc');
  const joins=`LEFT JOIN b${t} b ON b.id=c.oi LEFT JOIN a${t} a ON a.id=c.ni
    LEFT JOIN nodes op ON op.t=${p} AND op.k=${old}
    LEFT JOIN nodes np ON np.t=${p} AND np.k=${now}`;
  return {joins,old,now,before,after,prior};
}

function relate(db,r,source='nodes c') {
  const {i,child:{t}}=r;
  const {joins,old,now,before,after,prior}=joinSql(r);
  // Conflicted children are counted separately. The target must be unique
  // in both periods for a stable edge, even if only the current side exists.
  db.exec(`INSERT INTO links
    SELECT ${i},c.id,np.id,
      (SELECT result FROM classifications WHERE (bs,ns,same,prior,conflict)=
        (${before},${after},${old} IS ${now},${prior},coalesce(np.cls>=4,0))),
      (${old} IS ${now} AND ${before}=1 AND ${after}=1)
    FROM ${source} ${joins} WHERE c.t=${t} AND c.cls<=3`);
}

function copies(db,{mapping,m,r,f,g},source='links e',scope='') {
  if (mapping.mode!=='copy') return;
  const p=r.parent.t,c=r.child.t;
  db.exec(`INSERT INTO issues SELECT ${m},e.c,e.p,
      (SELECT kind FROM copy_rules WHERE (paired,was_same,is_same)=
        (e.stable,ob.v${f} IS oc.v${g},b.v${f} IS a.v${g}))
    FROM ${source}
    CROSS JOIN nodes np ON np.id=e.p CROSS JOIN nodes nc ON nc.id=e.c
    CROSS JOIN a${p} b ON b.id=np.ni CROSS JOIN a${c} a ON a.id=nc.ni
    LEFT JOIN b${p} ob ON ob.id=np.oi LEFT JOIN b${c} oc ON oc.id=nc.oi
    WHERE e.i=${r.i} AND (e.result&16)!=0 AND b.v${f}<>a.v${g};
    INSERT OR IGNORE INTO roots SELECT c,${g},0 FROM issues WHERE m=${m}${scope};`);
}

function connect(db,graph) {
  db.exec('BEGIN;');
  for (const s of graph.tables) changed(db,s);
  for (const r of graph.relations) relate(db,r);
  db.exec(`CREATE UNIQUE INDEX links_child ON links(i,c);
    CREATE INDEX links_parent ON links(p,i,c) WHERE (result&16)!=0;`);
  for (const m of graph.maps) copies(db,m);
  db.exec('CREATE INDEX issues_child ON issues(c); COMMIT;');
}

// One row per (root cell, reached cell). Alternate frontiers on disk and
// retain one witness predecessor. A confirmed first hop outranks a parallel
// dependency. Later hops cannot promote a dependency to a confirmed error.
function walk(db,starts='roots') {
  db.exec(`CREATE TEMP TABLE frontier(root,sf,id,f,changed);
    CREATE TEMP TABLE following(root,sf,id,f,changed);
    INSERT INTO frontier SELECT id,f,id,f,changed FROM ${starts}; BEGIN;`);
  const q=sql=>db.prepare(sql);
  let remaining=limit-(starts==='roots'?0:q('SELECT count(*) n FROM visited').get().n);
  function advance(src,dst) {
    const next=q(`INSERT OR IGNORE INTO visited
      SELECT root,sf,c,g,id,f,m,stable,?,confirmed FROM (
      SELECT x.root,x.sf,e.c,a.g,x.id,x.f,a.m,e.stable,
        (x.changed=1 AND z.kind IS 1) AS confirmed,
        row_number() OVER (PARTITION BY x.root,x.sf,e.c,a.g
          ORDER BY (x.changed=1 AND z.kind IS 1) DESC,a.m,x.id,x.f) AS choice
      FROM ${src} x CROSS JOIN links e ON e.p=x.id AND (e.result&16)!=0
      CROSS JOIN maps a ON a.i=e.i AND a.f=x.f
      LEFT JOIN issues z ON z.m=a.m AND z.c=e.c
      WHERE (x.root,x.sf)!=(e.c,a.g)
        AND NOT EXISTS(SELECT 1 FROM visited v WHERE (v.root,v.sf,v.id,v.f)=(x.root,x.sf,e.c,a.g))
      ) WHERE choice=1 LIMIT ?`);
    const fill=q(starts==='roots'
      ?`INSERT INTO ${dst} SELECT root,sf,id,f,0 FROM visited WHERE hops=?`
      :`INSERT INTO ${dst} SELECT v.root,v.sf,v.id,v.f,0 FROM ${starts} s
        CROSS JOIN visited v ON v.root=s.id AND v.sf=s.f WHERE v.hops=?`);
    const clear=q(`DELETE FROM ${src}`);
    return depth=>{
      const n=next.run(depth,remaining+1).changes;
      if (n>remaining) throw Error('External lineage exceeds the 25000000 reachable pair limit');
      remaining-=n;
      clear.run();
      if (!n) return false;
      fill.run(depth);
      return true;
    };
  }
  db.exec('CREATE INDEX IF NOT EXISTS by_hop ON visited(hops);');
  const steps=[advance('frontier','following'),advance('following','frontier')];
  for (let depth=1; steps[(depth-1)%2](depth); depth++) {
    if (depth>100000) throw Error('External lineage exceeds the 100000 hop limit');
  }
  db.exec('COMMIT; DROP TABLE frontier; DROP TABLE following;');
}

export async function lineageExternal(plan,base,options) {
  if (options.stateDir) {
    const {incrementalLineage}=await import('./lineage-state.mjs');
    return incrementalLineage(plan,base,options,compile(plan),
      {init,load,connect,walk,reportGraph,projection,sourceFile,relate,changed,copies});
  }
  return withTraceDatabase(options,async (db,memory)=>{
    const graph=compile(plan);
    init(db,graph);
    const files=await load(db,graph,base,memory);
    connect(db,graph);
    walk(db);
    return reportGraph(db,graph,files,options);
  });
}

// Failed scans never publish a partial event file. Write alongside the
// destination, then use an exclusive hard link so existing data is safe.
function eventFile(destination,build) {
  if (!destination) return build(null);
  const dir=mkdtempSync(path.join(path.dirname(destination),'.mf-lineage-'));
  try {
    const file=path.join(dir,'events');
    const fd=openSync(file,'wx',0o600);
    let result, count=0;
    try {
      function emit(event) {
        const data=Buffer.from(JSON.stringify(event)+'\n');
        for (let n=0;n<data.length;) {
          const bytes=writeSync(fd,data,n,data.length-n);
          if (!bytes) throw Error('Incomplete event file write');
          n+=bytes;
        }
        count++;
      }
      result=build(emit);
      emit({type:'end',records:count,ok:result.report.ok});
      fsyncSync(fd);
    } finally { closeSync(fd); }
    linkSync(file,destination);
    result.report.report.events={file:destination,lines:count,format:'moonfriction.lineage.v1'};
    return result;
  } finally { rmSync(dir,{recursive:true,force:true}); }
}

function reportGraph(db,graph,files,{events,cap}) {
  return eventFile(events,emit=>{
    const q=sql=>db.prepare(sql);
    const {tables,relations,maps}=graph;
    const report={mode:'external',bounded_examples:true,examples_truncated:false,
      sample_limits:{per_collection:cap,conflict_spans_per_snapshot:spanLimit,
        max_sample_hops:pathLimit,total_example_bytes:byteLimit},
      tables:[],relationships:[],mappings:[],roots:[],cells:[]};
    let bad=false,room=byteLimit;
    function take(value) {
      const cost=Buffer.byteLength(JSON.stringify(value))+1;
      if (cost>room) {report.examples_truncated=true; return false;}
      room-=cost;
      return true;
    }
    const byId=q('SELECT t,k,oi,ni FROM nodes WHERE id=?');
    const byRow=tables.map(({t})=>[0,1].map(i=>q('SELECT * FROM '+snapshot(t,i)+' WHERE id=?')));
    const numbers=new Map();
    function cell(id,f) {
      const {t,k,oi,ni}=byId.get(id);
      const {table,fields}=tables[t];
      const a=byRow[t][1].get(ni), b=oi==null?null:byRow[t][0].get(oi);
      return {record:{table:table.name,key:keyValue(k),before_file:table.before,after_file:table.after,
          old_lines:b?[b.lo,b.hi]:undefined,new_lines:[a.lo,a.hi]},
        field:fields[f],before:b?JSON.parse(b['v'+f]):undefined,after:JSON.parse(a['v'+f])};
    }
    function index(id,f) {
      const key=id+'/'+f;
      if (numbers.has(key)) return numbers.get(key);
      const value=cell(id,f);
      if (!take(value)) return null;
      const n=report.cells.push(value)-1;
      numbers.set(key,n);
      return n;
    }
    const affected=q(`SELECT n.t,v.direct,count(DISTINCT v.id) n
      FROM visited v CROSS JOIN nodes n ON n.id=v.id GROUP BY n.t,v.direct`).all();
    emit?.({type:'header',format:'moonfriction.lineage.v1',tables:tables.map(s=>s.table),
      relationships:relations.map(r=>r.rel),mappings:maps.map(m=>m.mapping),files});
    for (const {table,t} of tables) {
      const sums=[0,0,0,0,0,0];
      for (const {cls,n} of q('SELECT cls,count(*) n FROM nodes WHERE t=? GROUP BY cls').iterate(t)) sums[cls]=n;
      const row={table:table.name,keys:table.keys,before_file:table.before,after_file:table.after,
        old_rows:files[t][0].rows,new_rows:files[t][1].rows,added:sums[1],removed:sums[2],retained:sums[3],
        conflict_count:sums[4]+sums[5],conflicts:[],direct_affected_rows:0,potential_affected_rows:0};
      for (const a of affected) if (a.t===t) row[a.direct?'direct_affected_rows':'potential_affected_rows']=a.n;
      if (row.conflict_count) {
        bad=true;
        const spans=[0,1].map(side=>q(`SELECT lo,hi FROM ${snapshot(t,side)} WHERE k=? ORDER BY id LIMIT ?`));
        for (const v of q('SELECT k,cls,oc,nc FROM nodes WHERE t=? AND cls>=4 ORDER BY cls,id LIMIT ?').iterate(t,emit?-1:cap)) {
          const conflict={key:keyValue(v.k),reason:v.cls===4?'empty_key':'duplicate_key',
            old_count:v.oc,new_count:v.nc,old_lines:[],new_lines:[]};
          for (const side of [0,1]) {
            const list=side?conflict.new_lines:conflict.old_lines;
            for (const {lo,hi} of spans[side].iterate(v.k,emit?-1:spanLimit)) {
              emit?.({type:'conflict',table:table.name,key:conflict.key,reason:conflict.reason,side,lines:[lo,hi]});
              if (list.length<spanLimit) list.push([lo,hi]);
            }
          }
          if (v.oc>spanLimit || v.nc>spanLimit) { conflict.lines_truncated=true; report.examples_truncated=true; }
          if (row.conflicts.length<cap && take(conflict)) row.conflicts.push(conflict);
        }
        if (row.conflict_count>row.conflicts.length) report.examples_truncated=true;
      }
      report.tables.push(row);
    }
    const excluded=q('SELECT coalesce(sum(nc),0) n FROM nodes WHERE t=? AND cls>=4');
    for (const r of relations) {
      const {i,rel,parent:{t:p},child:{t}}=r;
      const rr={relationship:rel,findings:[],finding_count:0,finding_counts:{},current_matched_links:0,
        stable_links:0,excluded_conflicted_links:excluded.get(t).n};
      for (const v of q('SELECT result,stable,count(*) n FROM links WHERE i=? GROUP BY result,stable').iterate(i)) {
        if (v.result&128) bad=true;
        if (v.result&32) rr.excluded_conflicted_links+=v.n;
        if (v.result&16) {
          rr.current_matched_links+=v.n;
          if (v.stable) rr.stable_links+=v.n;
        }
        if (v.result&15) {
          const reason=reasons[v.result&15];
          if (!reason) throw Error('Unknown reference result');
          rr.finding_count+=v.n;
          rr.finding_counts[reason]=(rr.finding_counts[reason]??0)+v.n;
        }
      }
      if (rr.finding_count) {
        const {joins,old,now,before,after}=joinSql(r);
        const query=q(`SELECT c.k,${old} oldref,${now} newref,b.lo blo,b.hi bhi,a.lo alo,a.hi ahi,
          ${before} bs,${after} ns,op.oi opi,np.ni npi,e.result FROM links e
          CROSS JOIN nodes c ON c.id=e.c ${joins} WHERE e.i=? AND (e.result&15)!=0 ORDER BY e.c LIMIT ?`);
        for (const d of query.iterate(i,emit?-1:cap)) {
          const span=(side,id)=>{ const {lo,hi}=byRow[p][side].get(id); return [[lo,hi]]; };
          const finding={key:keyValue(d.k),reason:reasons[d.result&15],
            old_reference:keyValue(d.oldref),new_reference:keyValue(d.newref),
            old_child_lines:d.blo===null?undefined:[d.blo,d.bhi],new_child_lines:d.alo===null?undefined:[d.alo,d.ahi],
            old_parent_lines:d.bs===1?span(0,d.opi):[],new_parent_lines:d.ns===1?span(1,d.npi):[],
            old_status:stateLabel(d.bs),new_status:stateLabel(d.ns)};
          emit?.({type:'reference',relationship_index:i,...finding});
          if (rr.findings.length<cap && take(finding)) rr.findings.push(finding);
        }
        if (rr.findings.length<rr.finding_count) report.examples_truncated=true;
      }
      report.relationships.push(rr);
    }
    for (const {mapping,m,r,f,g} of maps) {
      const rel=report.relationships[r.i];
      const mr={mapping,current_links:rel.current_matched_links,stable_links:rel.stable_links,
        mismatches:[],mismatch_count:0,mismatch_counts:{}};
      for (const a of q('SELECT kind,count(*) n FROM issues WHERE m=? GROUP BY kind').iterate(m)) {
        if (!kinds[a.kind]) throw Error('Unknown copy result');
        mr.mismatch_counts[kinds[a.kind]]=a.n;
        mr.mismatch_count+=a.n;
        bad=true;
      }
      if (mr.mismatch_count) {
        for (const {c,p,kind} of q('SELECT c,p,kind FROM issues WHERE m=? ORDER BY c LIMIT ?').iterate(m,emit?-1:cap)) {
          emit?.({type:'mismatch',mapping_index:m,kind:kinds[kind],source:cell(p,f),target:cell(c,g)});
          if (mr.mismatches.length>=cap) continue;
          const item={kind:kinds[kind],source:index(p,f),target:index(c,g)};
          if (item.source!==null && item.target!==null && take(item)) mr.mismatches.push(item);
        }
        if (mr.mismatches.length<mr.mismatch_count) report.examples_truncated=true;
      }
      report.mappings.push(mr);
    }
    report.roots_count=q('SELECT count(*) n FROM roots').get().n;
    report.affected_count=q('SELECT count(*) n FROM visited').get().n;
    report.direct_count=q('SELECT count(*) n FROM visited WHERE direct=1').get().n;
    report.potential_count=report.affected_count-report.direct_count;
    const mismatches=q('SELECT m FROM issues WHERE c=? ORDER BY m');
    const counts=q('SELECT count(*) n,coalesce(sum(direct),0) d FROM visited WHERE root=? AND sf=?');
    const effects=q('SELECT * FROM visited WHERE root=? AND sf=? ORDER BY id,f LIMIT ?');
    const prev=q('SELECT * FROM visited WHERE (root,sf,id,f)=(?,?,?,?)');
    for (const {id,f,changed} of q('SELECT * FROM roots ORDER BY id,f LIMIT ?').iterate(emit?-1:cap)) {
      const failures=mismatches.all(id).filter(v=>maps[v.m].g===f).map(v=>v.m);
      const {n,d}=counts.get(id,f);
      const info={changed:!!changed,mismatch_mappings:failures,affected_count:n,direct_count:d,potential_count:n-d};
      emit?.({type:'root',id:[id,f],cell:cell(id,f),...info});
      const start=report.roots.length<cap?index(id,f):null;
      const root={cell:start,...info,affected:[]};
      const sampled=start!==null && take(root);
      if (sampled) report.roots.push(root);
      if (!n || (!sampled && !emit)) continue;
      for (const v of effects.iterate(id,f,emit?-1:cap)) {
        const kind=v.direct?'direct_mismatch':'potential_downstream';
        emit?.({type:'affected',root:[id,f],id:[v.id,v.f],previous:[v.prev,v.pf],
          mapping_index:v.m,stable_reference:!!v.stable,hops:v.hops,kind,cell:cell(v.id,v.f)});
        if (!sampled || root.affected.length>=cap || v.hops>pathLimit || room<=0) continue;
        const steps=[];
        let step=v;
        while (step) {
          const ref=index(step.id,step.f);
          if (ref===null) break;
          steps.push({cell:ref,mapping_index:step.m,stable_reference:!!step.stable});
          if (step.prev===id && step.pf===f) break;
          step=prev.get(id,f,step.prev,step.pf);
        }
        if (steps.length!==v.hops) {report.examples_truncated=true;continue;}
        const target=steps[0].cell;
        steps.push({cell:start});
        const effect={kind,hops:v.hops,target,path:steps.reverse()};
        if (take(effect)) root.affected.push(effect);
      }
      root.affected.sort((a,b)=>a.hops-b.hops);
      if (root.affected.length<n) report.examples_truncated=true;
    }
    if (report.roots.length<report.roots_count) report.examples_truncated=true;
    return {report:{ok:!bad,complete:true,report},exitCode:bad?1:0};
  });
}
