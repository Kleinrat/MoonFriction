// A delivery manifest is inert, canonical JSON Lines, never a database to open.
// All SQLite databases below are private, freshly created scratch indexes.
import {createHash} from 'node:crypto';
import {createReadStream, statSync, mkdtempSync, rmSync, openSync, closeSync,
  writeSync, fsyncSync, linkSync} from 'node:fs';
import {join, dirname, basename} from 'node:path';
import {tmpdir} from 'node:os';
import {DatabaseSync} from 'node:sqlite';
import {diskOptions, scanCsv} from './disk-csv.mjs';
import {new_manifest_external_projection, manifest_external_projection_error,
  manifest_external_value_columns, project_manifest_external_row,
  validate_manifest_external_record, classify_manifest_external,
  manifest_external_next_number} from '../_build/js/release/build/src/api/api.js';

const format = 'moonfriction.csv-delivery-manifest.v2.ndjson';
const json = JSON.stringify;
const hash = v => createHash('sha256').update(v).digest('hex');
const digest = v => typeof v === 'string' && /^[a-f0-9]{64}$/.test(v);
const strings = v => Array.isArray(v) && v.every(s => typeof s === 'string' && s.isWellFormed());
const eq = (a,b) => json(a) === json(b);
const uint = v => Number.isInteger(v) && v >= 0 && v <= 2147483647;
const shape = (v, keys) => v && typeof v === 'object' && !Array.isArray(v) &&
  Object.keys(v).length === keys.length && keys.every(k => Object.hasOwn(v,k));
function projection(header, keys, groups) {
  if (![header,keys,groups].every(strings)) throw Error('Invalid manifest column selection');
  const p = new_manifest_external_projection(header,keys,groups);
  const e = manifest_external_projection_error(p);
  if (e) throw Error(e);
  return p;
}
function scratch(db, budget) {
  db.exec(`PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=FILE;
    PRAGMA trusted_schema=OFF; PRAGMA cache_size=-${Math.max(256,Math.floor(budget*1024/2))};
    PRAGMA mmap_size=0; BEGIN`);
}
function query(db, sql) {
  const st = db.prepare(sql);
  st.setReturnArrays(true);
  return st;
}
function writer(file, maxLine) {
  const fd = openSync(file,'wx',0o600);
  let parts=[], size=0, state=createHash('sha256');
  function flush() {
    if (!size) return;
    const block=Buffer.from(parts.join(''));
    for(let i=0;i<block.length;) {
      const n=writeSync(fd,block,i,block.length-i);
      if(!n) throw Error('Short manifest write');
      i+=n;
    }
    if(state) state.update(block);
    parts=[]; size=0;
  }
  return {line(value) {
    const line=json(value)+'\n';
    const length=Buffer.byteLength(line);
    if(length>maxLine) throw Error('Manifest record exceeds external memory record limit');
    parts.push(line); size+=length; if(size>=65536) flush();
  }, finish() {
    flush();
    const pin=state.digest('hex'); state=null;
    this.line({manifest_sha256:pin}); flush(); fsyncSync(fd); return pin;
  }, close() { closeSync(fd); }};
}
// The report remains bounded even when individual key values are large.
function evidence(budget) {
  const limit=Math.min(2*1048576, Math.max(4096, budget*1048576/4));
  const counts={}, samples={}, sampleBytes={};
  const names=['missing','added','moved','value_changed','ambiguous','group_balances',
    'missing_ranges','missing_sequences','rekey_suspicions'];
  // Reserve a share for every evidence class so a huge missing-record list
  // cannot starve movement, group-balance or candidate-cause samples.
  const quota=Math.floor(limit/names.length);
  for(const name of names) { counts[name]=0; samples[name]=[]; sampleBytes[name]=0; }
  function add(name, value) {
    counts[name]++;
    if(samples[name].length>=100 || sampleBytes[name]>=quota) return;
    const n=Buffer.byteLength(json(value));
    if(sampleBytes[name]+n>quota) return;
    sampleBytes[name]+=n; samples[name].push(value);
  }
  return {counts,samples,add};
}
const cols=['expected_count','received_count','missing_count','added_count','moved_out',
  'moved_in','ambiguous_expected','ambiguous_received'];
function ledger(db, budget) {
  db.exec('CREATE TABLE balances(grp TEXT PRIMARY KEY,'+cols.map(c=>c+' INTEGER NOT NULL').join(',')+') WITHOUT ROWID');
  const put=db.prepare('INSERT INTO balances VALUES('+Array(9).fill('?').join(',')+
    ') ON CONFLICT(grp) DO UPDATE SET '+cols.map(c=>c+'='+c+'+excluded.'+c).join(','));
  const groups=new Map();
  let charge=0;
  function flush() {
    for(const [g,counts] of groups) put.run(g,...counts);
    groups.clear(); charge=0;
  }
  function count(g, index) {
    let a=groups.get(g);
    if(!a) {
      if(charge>=budget*1048576/4) flush();
      charge+=256+g.length*2;
      groups.set(g,a=Array(8).fill(0));
    }
    a[index]++;
  }
  function* rows(producerOnly=false) {
    flush();
    for(const [g,...values] of query(db,'SELECT * FROM balances ORDER BY grp').iterate()) {
      const [old,now,missing,added,out,into,conflictOld,conflictNew]=values;
      if(now-old!==added-missing+into-out+conflictNew-conflictOld && !producerOnly)
        throw Error('Manifest group ledger inconsistent');
      yield {group:JSON.parse(g),...Object.fromEntries(cols.map((c,i)=>[c,values[i]])),
        disappeared:old>0&&now===0,count_offset:missing>0&&now>=old};
    }
  }
  return {count,rows};
}
async function create(source, destination, batch, keys, groups, db, budget, maxLine) {
  // Key uniqueness only; source values are never retained.
  db.exec('CREATE TABLE keys(key TEXT PRIMARY KEY, lo INTEGER) WITHOUT ROWID');
  const insert=db.prepare('INSERT INTO keys VALUES(?,?)');
  const book=ledger(db,budget);
  // Stage next to destination and publish with atomic, non-overwriting hard link.
  const stage=mkdtempSync(join(dirname(destination),'.moonfriction-manifest-'));
  try {
    const file=join(stage,'manifest');
    const out=writer(file,maxLine);
    let p, sourceInfo, pin;
    try {
      sourceInfo=await scanCsv(source,{memoryMiB:budget,onHeader(header) {
        p=projection(header,keys,groups);
        out.line({format,batch_id:batch,source_name:basename(source),header,keys,groups,
          value_columns:manifest_external_value_columns(p)});
      },onRow(cells,lo,hi,index) {
        if(!uint(index)||!uint(lo)||!uint(hi)) throw Error('Manifest row limit exceeded');
        if(!project_manifest_external_row(p,cells,true,(key,group,values) => {
          const k=json(key);
          try {insert.run(k,lo);}
          catch(e) {
            if(e.errcode===1555 || e.errcode===2067) throw Error('Duplicate producer key at CSV line '+lo);
            throw e;
          }
          book.count(json(group),0);
          out.line([key,group,lo,hi,hash(json(values))]);
        })) throw Error('Invalid producer row or empty producer key/group at CSV line '+lo);
      }});
      if(!p) throw Error('Missing source header');
      out.line({row_count:sourceInfo.rows,file_bytes:sourceInfo.bytes,file_sha256:sourceInfo.sha256});
      pin=out.finish();
    } finally {out.close();}
    const partitions=[];
    let partition_count=0, partitionRows=0, sampleBytes=0;
    for(const b of book.rows(true)) {
      partition_count++;
      partitionRows+=b.expected_count;
      const example={group:b.group,count:b.expected_count};
      const n=Buffer.byteLength(json(example));
      if(partitions.length<100 && sampleBytes+n<=Math.min(1048576,budget*1048576/4)) {
        partitions.push(example); sampleBytes+=n;
      }
    }
    if(partitionRows!==sourceInfo.rows) throw Error('Producer partition counts disagree');
    db.exec('COMMIT');
    linkSync(file,destination);
    return {report:{ok:true,complete:true,external:true,manifest:destination,batch_id:batch,
      row_count:sourceInfo.rows,partitions,partition_count,partitions_truncated:partitions.length<partition_count,
      file_sha256:sourceInfo.sha256,manifest_sha256:pin},exitCode:0};
  } finally {rmSync(stage,{recursive:true,force:true});}
}
async function* lines(file, maxLine) {
  if(!statSync(file).isFile()) throw Error('Expected a regular manifest file');
  let chunks=[], n=0;
  for await(const block of createReadStream(file,{highWaterMark:65536})) {
    let pos=0;
    while(pos<block.length) {
      const end=block.indexOf(10,pos);
      const boundary=end<0?block.length:end+1;
      const piece=block.subarray(pos,boundary);
      n+=piece.length;
      if(n>maxLine) throw Error('Manifest record exceeds external memory record limit');
      chunks.push(piece);
      if(end>=0) {
        const line=chunks.length===1?chunks[0]:Buffer.concat(chunks,n);
        chunks=[]; n=0;
        yield line;
      }
      pos=boundary;
    }
  }
  if(n) throw Error('Incomplete manifest final line');
}
async function loadManifest(file, pin, insert, maxLine) {
  const state=createHash('sha256');
  const decoder=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true});
  let metadata, footer, actualPin, p, rows=0,lastEnd=0;
  for await(const line of lines(file,maxLine)) {
    const raw=decoder.decode(line.subarray(0,-1));
    const v=JSON.parse(raw);
    if(raw!==json(v)) throw Error('Manifest lines must be canonical JSON');
    if(actualPin) throw Error('Unexpected data after manifest SHA-256');
    if(!metadata) {
      if(!shape(v,['format','batch_id','source_name','header','keys','groups','value_columns'])||
        v.format!==format || typeof v.batch_id!=='string'||!v.batch_id.trim()||!v.batch_id.isWellFormed()||
        typeof v.source_name!=='string'||!v.source_name.trim()||!v.source_name.isWellFormed()) throw Error('Invalid external manifest metadata');
      p=projection(v.header,v.keys,v.groups);
      if(!eq(v.value_columns,manifest_external_value_columns(p))) throw Error('Inconsistent value columns');
      // A header can have physical breaks inside quoted column names.
      lastEnd=1+v.header.reduce((n,col)=>n+(col.match(/\r\n|\r|\n/g)?.length??0),0);
      metadata=v;
    } else if(footer) {
      if(!shape(v,['manifest_sha256'])||!digest(v.manifest_sha256)) throw Error('Invalid manifest digest footer');
      actualPin=state.digest('hex');
      if(actualPin!==v.manifest_sha256) throw Error('Manifest payload SHA-256 mismatch');
      if(pin!==undefined&&pin!==actualPin) throw Error('Manifest SHA-256 does not match trusted producer pin');
      continue;
    } else if(Array.isArray(v)) {
      const [key,group,lo,hi,h]=v;
      if(v.length!==5||!strings(key)||!strings(group)||!digest(h)||!uint(lo)||!uint(hi)||
        lo!==lastEnd+1||hi<lo||!validate_manifest_external_record(p,key,group,h)||!uint(++rows)) {
        throw Error('Invalid external manifest record/physical line span');
      }
      lastEnd=hi;
      insert.run(json(key),0,rows,json(group),lo,hi,h,0);
    } else {
      if(!shape(v,['row_count','file_bytes','file_sha256'])||!uint(v.row_count)||
        v.row_count!==rows||!Number.isSafeInteger(v.file_bytes)||v.file_bytes<lastEnd||!digest(v.file_sha256))
        throw Error('Inconsistent manifest footer metadata');
      footer=v;
    }
    state.update(line);
  }
  if(!actualPin) throw Error('Incomplete external manifest');
  return {...metadata,...footer,manifest_sha256:actualPin};
}
const record = (r) => ({key:JSON.parse(r[0]),group:JSON.parse(r[3]),lines:[r[4],r[5]],value_sha256:r[6]});
async function verify(manifest, receivedFile, pin, db, budget, maxLine) {
  db.exec(`CREATE TABLE records(key TEXT, side INTEGER, seq INTEGER, grp TEXT, lo INTEGER, hi INTEGER,
    hash TEXT, blank INTEGER, PRIMARY KEY(key,side,seq)) WITHOUT ROWID`);
  const insert=db.prepare('INSERT INTO records VALUES(?,?,?,?,?,?,?,?)');
  const meta=await loadManifest(manifest,pin,insert,maxLine);
  let p, receivedHeader, comparable=false;
  const receivedInfo=await scanCsv(receivedFile,{memoryMiB:budget,onHeader(header) {
    receivedHeader=header;
    p=projection(header,meta.keys,meta.groups);
    comparable=eq(manifest_external_value_columns(p),meta.value_columns);
  },onRow(cells,lo,hi,index) {
    if(!uint(index)||!uint(lo)||!uint(hi)) throw Error('Manifest row limit exceeded');
    if(!project_manifest_external_row(p,cells,false,(key,group,values,blank)=> {
      insert.run(json(key),1,index,json(group),lo,hi,hash(json(values)),Number(blank));
    })) throw Error('Invalid received row at CSV line '+lo);
  }});
  if(!p) throw Error('Missing received header');
  const ev=evidence(budget), book=ledger(db,budget);
  ev.counts.ambiguous_expected=0; ev.counts.ambiguous_received=0;
  ev.counts.changed_groups=0; ev.counts.disappeared_groups=0; ev.counts.count_offset_groups=0;
  db.exec(`CREATE TABLE differences(seq INTEGER, side INTEGER, key TEXT, grp TEXT, lo INTEGER, hi INTEGER,
    hash TEXT, PRIMARY KEY(side,seq)) WITHOUT ROWID`);
  const difference=db.prepare('INSERT INTO differences VALUES(?,?,?,?,?,?,?)');
  function diff(r) {difference.run(r[2],r[1],r[0],r[3],r[4],r[5],r[6]);}
  let active,old,current,n=0,small=[],smallBytes=0,prefix=true,spansMatch=true;
  function finish() {
    if(active===undefined) return;
    const flags=classify_manifest_external(!!old,n,!!current?.[7],old?.[3]??'',current?.[3]??'',
      old?.[6]??'',current?.[6]??'',comparable);
    if(flags&1) { book.count(old[3],2); ev.add('missing',record(old)); diff(old); if(old[2]<=receivedInfo.rows) prefix=false; }
    else if(flags&2) {book.count(current[3],3); ev.add('added',record(current)); diff(current); prefix=false;}
    else if(flags&16) {
      if(old){ book.count(old[3],6); ev.counts.ambiguous_expected++; }
      book.count(current[3],7); ev.counts.ambiguous_received+=n;
      ev.add('ambiguous',{key:JSON.parse(active),reason:current[7]?'empty_key':'duplicate_key',
        expected:old?[record(old)]:[],received:small.map(record),expected_count:old?1:0,
        received_count:n,received_truncated:small.length<n});
      prefix=false;
    } else {
      if(flags&4) {book.count(old[3],4); book.count(current[3],5);
        ev.add('moved',{key:JSON.parse(active),expected:record(old),received:record(current)});}
      if(flags&8) ev.add('value_changed',{key:JSON.parse(active),expected:record(old),received:record(current)});
      if(flags||old[2]!==current[2]) prefix=false;
      if(old[4]!==current[4]||old[5]!==current[5]) spansMatch=false;
    }
  }
  for(const row of query(db,'SELECT * FROM records ORDER BY key,side,seq').iterate()) {
    if(row[0]!==active) {
      finish(); active=row[0]; old=undefined; current=undefined; n=0; small=[];smallBytes=0;
    }
    if(row[1]===0) {
      if(old) throw Error('Manifest contains duplicate producer key');
      old=row; book.count(row[3],0);
    } else {
      book.count(row[3],1);
      if(!current) current=row;
      else book.count(row[3],7);
      n++;
      const size=(row[0].length+row[3].length)*2+160;
      if(small.length<10&&smallBytes+size<=Math.min(262144,budget*1048576/8)) {small.push(row);smallBytes+=size;}
    }
  }
  finish();
  let totalOld=0,totalNew=0;
  for(const b of book.rows()){
    totalOld+=b.expected_count; totalNew+=b.received_count;
    if(b.missing_count||b.added_count||b.moved_out||b.moved_in||b.ambiguous_expected||b.ambiguous_received) ev.counts.changed_groups++;
    if(b.disappeared) ev.counts.disappeared_groups++;
    if(b.count_offset) ev.counts.count_offset_groups++;
    ev.add('group_balances',b);
  }
  if(totalOld!==meta.row_count||totalNew!==receivedInfo.rows) throw Error('Manifest row ledger inconsistent');
  if(ev.counts.missing) {
    missingRanges(db,ev,meta.row_count);
    missingSequences(db,ev);
  }
  if(comparable&&meta.value_columns.length&&ev.counts.added&&ev.counts.missing) rekey(db,ev);
  const headerMatch=eq(meta.header,receivedHeader);
  const fileMatch=receivedInfo.sha256===meta.file_sha256;
  const clean=headerMatch&&!['missing','added','moved','value_changed','ambiguous'].some(k=>ev.counts[k]);
  if(fileMatch&&(meta.file_bytes!==receivedInfo.bytes||!clean||!spansMatch||!prefix||
    totalOld!==totalNew)) throw Error('Manifest snapshot disagrees with producer bytes');
  const ok=fileMatch&&clean;
  db.exec('COMMIT');
  return {report:{ok,complete:true,external:true,batch_id:meta.batch_id,source_name:meta.source_name,
    manifest_sha256:meta.manifest_sha256,integrity_pin_checked:pin!==undefined,
    file_match:fileMatch,source_file_sha256:meta.file_sha256,received_file_sha256:receivedInfo.sha256,
    expected_file_bytes:meta.file_bytes,received_file_bytes:receivedInfo.bytes,
    report:{expected_rows:totalOld,received_rows:totalNew,expected_header:meta.header,received_header:receivedHeader,
      value_comparison_available:comparable,...ev.samples,counts:ev.counts,
      truncated:Object.fromEntries(Object.entries(ev.samples).map(([k,v])=>[k,v.length<ev.counts[k]])),
      prefix_truncation_candidate:prefix&&headerMatch&&comparable&&totalNew>0&&totalNew<totalOld}},
    exitCode:ok?0:1};
}
// Deferred evidence is only computed on actual differences.
function missingRanges(db,ev,total) {
  db.exec('CREATE UNIQUE INDEX old_seq ON records(seq) WHERE side=0');
  const keyAt=query(db,'SELECT key FROM records WHERE side=0 AND seq=?');
  const neighbors=query(db,'SELECT lo,hi FROM records WHERE key=? AND side=1 ORDER BY seq LIMIT 10');
  const neighborCount=query(db,'SELECT COUNT(*) FROM records WHERE key=? AND side=1');
  function spans(seq) {
    const key=keyAt.get(seq)?.[0];
    return key===undefined ? [[],0] : [[...neighbors.iterate(key)],neighborCount.get(key)[0]];
  }
  let first,last;
  function finish() {
    if(!first) return;
    const start=first[0],end=last[0];
    // Avoid index lookups for evidence beyond the sample limit.
    const [previous,pn]=ev.counts.missing_ranges<100?spans(start-1):[[],0];
    const [next,nn]=ev.counts.missing_ranges<100?spans(end+1):[[],0];
    ev.add('missing_ranges',{kind:end===total?'end_gap':start===1?'start_gap':'internal_gap',
      expected_rows:end-start+1,expected_lines:[first[2],last[3]],first_key:JSON.parse(first[1]),
      last_key:JSON.parse(last[1]),previous_received_lines:previous,next_received_lines:next,
      previous_received_count:pn,next_received_count:nn});
  }
  for(const r of query(db,'SELECT seq,key,lo,hi FROM differences WHERE side=0 ORDER BY seq').iterate()) {
    if(last&&r[0]!==last[0]+1) {finish();first=undefined;}
    first??=r; last=r;
  }
  finish();
}
function missingSequences(db,ev) {
  // Numeric token ordering is lexicographic only within equal widths.
  db.exec(`CREATE TABLE missing_numeric(grp TEXT,prefix TEXT,width INTEGER,num TEXT,key TEXT,
    PRIMARY KEY(grp,prefix,width,num,key)) WITHOUT ROWID`);
  const put=db.prepare('INSERT INTO missing_numeric VALUES(?,?,?,?,?)');
  for(const [g,k] of query(db,'SELECT grp,key FROM differences WHERE side=0').iterate()) {
    const key=JSON.parse(k), num=key.pop();
    if(/^[0-9]+$/.test(num)) put.run(g,json(key),num.length,num,k);
  }
  let first,last,n=0;
  function finish() {
    if(n>=2) ev.add('missing_sequences',{group:JSON.parse(first[0]),first_key:JSON.parse(first[4]),
      last_key:JSON.parse(last[4]),count:n});
  }
  for(const r of query(db,'SELECT * FROM missing_numeric ORDER BY grp,prefix,width,num,key').iterate()) {
    if(!last||r[0]!==last[0]||r[1]!==last[1]||r[2]!==last[2]||
        !manifest_external_next_number(last[3],r[3])) {finish();first=r;n=0;}
    last=r;n++;
  }
  finish();
}
function rekey(db,ev) {
  db.exec('CREATE INDEX differences_sig ON differences(grp,hash,side,seq)');
  let signature,old=[],now=[],oldN=0,newN=0,charge=0;
  function finish() {
    if(oldN&&newN) ev.add('rekey_suspicions',{hypothesis:'same_partition_and_non_key_fingerprint_possible_rekey',
      expected:old,received:now,ambiguous:oldN!==1||newN!==1,
      expected_count:oldN,received_count:newN,expected_truncated:old.length<oldN,received_truncated:now.length<newN});
  }
  for(const [seq,side,key,grp,lo,hi,h] of query(db,'SELECT * FROM differences ORDER BY grp,hash,side,seq').iterate()) {
    const sig=grp+'\t'+h;
    if(sig!==signature) {finish(); signature=sig;old=[];now=[];oldN=0;newN=0;charge=0;}
    const dest=side?now:old;
    if(side) newN++;else oldN++;
    const size=(grp.length+key.length)*2+160;
    if(dest.length<10&&charge+size<=262144){dest.push(record([key,side,seq,grp,lo,hi,h]));charge+=size;}
  }
  finish();
}
export async function manifestExternal(raw, parseOptions) {
  const {args,memoryMiB,tempDir}=diskOptions(raw);
  const [operation,first,second,...options]=args;
  if(!first||!second||first.startsWith('--')||second.startsWith('--')) throw Error('Expected csv manifest create SOURCE MANIFEST or verify MANIFEST RECEIVED');
  const budget=memoryMiB??4, maxLine=Math.max(65536,Math.floor(budget*1048576/4));
  const dir=mkdtempSync(join(tempDir??tmpdir(),'moonfriction-manifest-'));
  let db;
  try {
    db=new DatabaseSync(join(dir,'scratch.sqlite'));
    scratch(db,budget);
    if(operation==='create'){
      if(!basename(first).trim()) throw Error('Empty producer source name');
      const config=parseOptions(options,['--batch-id','--key','--group']);
      const batch=config.get('--batch-id')?.[0], keys=config.get('--key'),groups=config.get('--group');
      if(!batch?.trim()||!keys?.length||!groups?.length) throw Error('Manifest creation requires --batch-id ID --key COLUMN --group COLUMN');
      return await create(first,second,batch,keys,groups,db,budget,maxLine);
    }
    if(operation==='verify') {
      const config=parseOptions(options,['--manifest-sha256']);
      const pin=config.get('--manifest-sha256')?.[0];
      if(pin!==undefined&&!digest(pin)) throw Error('Expected lowercase SHA-256 manifest pin');
      return await verify(first,second,pin,db,budget,maxLine);
    }
    throw Error('Expected manifest create or verify');
  } finally {
    try {db?.close();} finally {rmSync(dir,{recursive:true,force:true});}
  }
}
