import {createReadStream} from 'node:fs';
import {stat, mkdtemp, link, rm, open} from 'node:fs/promises';
import path from 'node:path';
import {createHash} from 'node:crypto';
import {SnapshotStore, sha} from './snapshot-store.mjs';
import {open_snapshot_plan, snapshot_plan_info, open_snapshot_csv, push_csv_chunk,
  finish_csv_stream} from '../_build/js/release/build/src/api/api.js';

function contractJSON(value) {
  if (Array.isArray(value)) return value.map(contractJSON);
  if (value && typeof value === 'object' && !JSON.isRawJSON(value)) {
    return Object.fromEntries(Object.keys(value).sort().map(k => [k,contractJSON(value[k])]));
  }
  return value;
}

// A snapshot certifies every target row as well as storing its projected keys.
function validationVersion(schema, encoding) {
  // Unzoned datetime patterns used to synthesize UTC keys. Skip escaped
  // percent signs: %%z is literal text, while %%%z includes an offset.
  // Numeric padding and datetime "any" preserve all previously accepted keys.
  const localPattern = f => f.type === 'datetime' && f.format &&
    !['default','any'].includes(f.format) && !/%[zZ]/.test(f.format.replaceAll('%%',''));
  // Rounded TopoJSON arc indexes or quantized positions could pass validation.
  if (schema.fields.some(f => localPattern(f) ||
    (f.type === 'geojson' && f.format === 'topojson'))) return 5;
  // Older snapshots may have certified a UTF-16 shard under reversed byte order.
  if (new TextDecoder(encoding).encoding.startsWith('utf-16')) return 4;
  // Prior versions could discard Unicode signs and index the opposite key.
  // Even a non-key column can invalidate the target's row certification.
  if (schema.fields.some(f => (f.type === 'integer' || f.type === 'number') &&
                               f.bareNumber === false)) return 3;
  const rowRules = schema['x-moonfriction-rowRules'];
  const hasDecimalBounds = schema.fields.some(field => field.type === 'number' &&
    (field.constraints?.minimum !== undefined || field.constraints?.maximum !== undefined));
  return rowRules?.length || hasDecimalBounds ? 2 : 1;
}

function checkedPlan(bundle, target, fields) {
  const handle = open_snapshot_plan(bundle.text,target,JSON.stringify(fields));
  const info = JSON.parse(snapshot_plan_info(handle));
  if (!info.ok) throw Error(info.errors.map(e => e.message).join('; '));
  const item = bundle.descriptor.resources[info.target];
  const targetResource = bundle.manifest.resources[info.target];
  const encoding = targetResource.encoding ?? 'utf-8';
  const version = validationVersion(item.schema,encoding);
  const contract = sha(JSON.stringify(contractJSON([version,target,fields,item.schema,item.dialect ?? {},encoding])));
  return {...info,handle,contract};
}

function resourceHash(resource) {
  const raw = resource.hash;
  const i = raw?.indexOf(':') ?? -1;
  const hash = raw && createHash(i < 0 ? 'md5' : raw.slice(0,i));
  let size = 0;
  return {
    add(bytes) { size += bytes.length; if (hash) hash.update(bytes); },
    finish() {
      if (resource.bytes !== undefined && resource.bytes !== size) throw Error('Resource size mismatch: ' + resource.name);
      if (hash && hash.digest('hex') !== raw.slice(i+1).toLowerCase()) throw Error('Resource checksum mismatch: ' + resource.name);
    }
  };
}

function local(resource) {
  if (resource.location !== 'local' || !resource.paths?.length ||
      new Set(resource.paths).size !== resource.paths.length) throw Error('Expected distinct local CSV paths for ' + resource.name);
}

// Detect replacements and in-place edits across the different resource reads.
async function fileStamp(file) {
  const s = await stat(file,{bigint:true});
  return [s.dev,s.ino,s.size,s.mtimeNs,s.ctimeNs].join('/');
}

async function inspectTarget(ctx, previous, updating) {
  const r = ctx.manifest.resources[ctx.plan.target];
  local(r);
  const verifier = resourceHash(r);
  const files = [];
  for (const relative of r.paths) {
    const {file} = await ctx.contained(ctx.base,relative);
    const stamp = await fileStamp(file);
    const old = updating && previous.get(relative);
    const hash = createHash('sha256'), prefix = createHash('sha256'), suffix = createHash('sha256');
    let size = 0, lf = 0;
    for await (const bytes of createReadStream(file)) {
      verifier.add(bytes);
      hash.update(bytes);
      if (old) {
        const cut = Math.max(0,Math.min(bytes.length,old.size-size));
        prefix.update(bytes.subarray(0,cut));
        suffix.update(bytes.subarray(cut));
      }
      size += bytes.length;
      lf = Number(bytes[bytes.length-1] === 10);
    }
    files.push({file,stamp,path:relative,size,lf,hash:hash.digest('hex'),
      prefix:prefix.digest('hex'),suffix:suffix.digest('hex')});
  }
  verifier.finish();
  return files;
}

async function projectFile(ctx, index, part, reference, offset, start, onKey, onError, onBytes) {
  const dialect = ctx.descriptor.resources[index].dialect ?? {};
  const encoding = ctx.manifest.resources[index].encoding ?? 'utf-8';
  const session = open_snapshot_csv(ctx.plan.handle,index,reference,offset,
    JSON.stringify(start ? {...dialect,header:false} : dialect), onKey,
    (text,startLine,endLine) => onError({...JSON.parse(text),source:{path:part.path,startLine,endLine}}));
  const decoder = ctx.tableDecoder(encoding, part.path, start > 0);
  for await (const bytes of createReadStream(part.file,{start})) {
    onBytes(bytes);
    if (!push_csv_chunk(session,decoder.decode(bytes,{stream:true}))) break;
  }
  if (push_csv_chunk(session,'')) push_csv_chunk(session,decoder.decode());
  const report = JSON.parse(finish_csv_stream(session));
  if (!report.complete) throw Error(part.path + ': ' + report.errors.map(e => e.message).join('; '));
  if (offset + report.rows > 2147483647) throw Error('Resource exceeds supported row count');
  // An escaped final LF belongs to the last value. Appending can still change that key.
  if (reference && !report.atRecordBoundary) part.lf = 0;
  return report.rows;
}

async function synchronize(store, ctx, state, previous, parts) {
  const stats = {parsedRows:0,changedKeys:0,unchangedShards:0,appendedShards:0,rebuiltShards:0,removedShards:0};
  const index = ctx.plan.target;
  const paths = parts.map(p => p.path);
  const encoding = new TextDecoder(ctx.manifest.resources[index].encoding ?? 'utf-8').encoding;
  for (const part of parts) {
    const old = previous.get(part.path);
    if (part.hash === old?.hash) { stats.unchangedShards++; continue; }
    const append = encoding === 'utf-8' && old?.lf === 1 && part.size > old.size && part.prefix === old.hash;
    const hash = createHash('sha256');
    const add = store.stage();
    const baseRows = append ? old.rows : 0;
    const rows = await projectFile(ctx,index,part,true,baseRows,append ? old.size : 0,
      (_,key) => add(key), e => {throw Error(part.path + ' row ' + e.row + ': ' + e.message);},
      bytes => hash.update(bytes));
    if (hash.digest('hex') !== (append ? part.suffix : part.hash)) throw Error('Target changed during update: ' + part.path);
    stats.parsedRows += rows;
    stats[append ? 'appendedShards' : 'rebuiltShards']++;
    stats.changedKeys += store.applyShard({...part,rows:baseRows+rows},old,append);
  }
  const current = new Set(paths);
  for (const old of previous.values()) {
    if (current.has(old.path)) continue;
    stats.changedKeys += store.db.prepare('SELECT count(*) AS n FROM keys WHERE path=?').get(old.path).n;
    store.db.prepare('DELETE FROM shards WHERE path=?').run(old.path);
    stats.removedShards++;
  }
  if (state.revision === 0 || stats.appendedShards || stats.rebuiltShards || stats.removedShards ||
      JSON.stringify(paths) !== JSON.stringify(state.paths)) {
    state.revision++;
    state.paths = paths;
    store.save(state);
  }
  return {ok:true,revision:state.revision,stats};
}

async function validate(store, ctx, state, options) {
  const contains = store.db.prepare('SELECT 1 FROM keys WHERE k=? LIMIT 1');
  const errors = [], resources = [];
  let count = 0;
  const sources = ctx.plan.sources.filter(i => options.source === undefined ||
    ctx.manifest.resources[i].name === options.source);
  if (!sources.length) throw Error('No matching incoming foreign key for this target and source selection');
  for (const i of sources) {
    const r = ctx.manifest.resources[i];
    local(r);
    const hash = resourceHash(r);
    const fieldErrors = [], missing = [];
    let fieldCount = 0, missingCount = 0, rows = 0;
    for (const relative of r.paths) {
      const {file} = await ctx.contained(ctx.base,relative);
      rows += await projectFile(ctx,i,{file,path:relative},false,rows,0,
        (field,key,row,startLine,endLine) => {
          if (!contains.get(key)) {
            missingCount++;
            if (errors.length + missing.length < options.limit) missing.push({code:'foreign-key',resource:r.name,
              field,row,source:{path:relative,startLine,endLine},message:'No matching referenced row'});
          }
        }, e => {
          fieldCount++;
          if (errors.length + fieldErrors.length < options.limit) fieldErrors.push(e);
        }, bytes => hash.add(bytes));
    }
    hash.finish();
    count += fieldCount || missingCount;
    for (const e of (fieldCount ? fieldErrors : missing)) errors.push(e);
    resources.push({name:r.name,rows});
  }
  return {ok:count === 0,complete:true,scope:'foreign-keys',revision:state.revision,error_count:count,errors,resources};
}

function parseOptions(action,args) {
  const out = {limit:100};
  const seen = new Set();
  for (let i = 0; i < args.length;) {
    const flag = args[i++];
    if (flag === '--verify-keys' && action === 'validate' && !seen.has(flag)) {
      seen.add(flag); out.verify = true; continue;
    }
    const value = args[i++];
    if (seen.has(flag) || !value) throw Error('Invalid option: ' + flag);
    seen.add(flag);
    if (action === 'validate' && flag === '--source') out.source = value;
    else if (action === 'validate' && flag === '--max-errors' && /^\d+$/.test(value) && +value <= 1000000) out.limit = +value;
    else if (action === 'update' && flag === '--expect-revision' && /^\d+$/.test(value) && Number.isSafeInteger(+value)) out.expected = +value;
    else throw Error('Invalid option: ' + flag);
  }
  return out;
}

export async function indexCommand(action, args, prepare, contained) {
  if (action === 'verify' && args.length === 1) {
    await stat(args[0]);
    const store = new SnapshotStore(args[0]);
    try { store.db.exec('BEGIN'); return store.verify(); }
    finally { store.db.close(); }
  }
  const [manifest,indexFile,...rest] = args;
  if (!['build','update','validate'].includes(action) || !manifest || !indexFile ||
      (action === 'build' && rest.length < 2)) throw Error('Expected index build PACKAGE INDEX TARGET FIELD... | update PACKAGE INDEX | validate PACKAGE INDEX | verify INDEX');
  const building = action === 'build';
  const options = building ? {} : parseOptions(action,rest);
  const bundle = await prepare(manifest);
  if (bundle.report) throw Error(bundle.report.errors.map(e => e.message).join('; '));
  if (!building) await stat(indexFile);
  const dir = path.dirname(path.resolve(indexFile));
  const stage = building && await mkdtemp(path.join(dir,'.moonfriction-index-'));
  const file = building ? path.join(stage,'snapshot.sqlite') : indexFile;
  try {
    const store = new SnapshotStore(file,building);
    let result;
    try {
      store.db.exec(action === 'validate' ? 'BEGIN' : 'BEGIN IMMEDIATE');
      const state = building ? {revision:0,target:rest[0],fields:rest.slice(1),paths:[]} : store.state();
      if (options.expected !== undefined && options.expected !== state.revision) throw Error('Snapshot revision conflict');
      const plan = checkedPlan(bundle,state.target,state.fields);
      if (!building && state.contract !== plan.contract) throw Error('Stale snapshot schema, dialect or validation version; build a new index');
      state.contract = plan.contract;
      const ctx = {...bundle,plan,contained};
      const previous = new Map();
      for (const shard of store.shards()) previous.set(shard.path, shard);
      const parts = await inspectTarget(ctx,previous,action === 'update');
      if (action === 'validate') {
        if (JSON.stringify(parts.map(p => p.path)) !== JSON.stringify(state.paths) ||
            parts.some(p => previous.get(p.path)?.hash !== p.hash)) throw Error('Stale snapshot data; run index update');
        if (options.verify) store.verify();
        result = await validate(store,ctx,state,options);
      } else {
        result = await synchronize(store,ctx,state,previous,parts);
      }
      for (const part of parts) {
        const {file} = await contained(ctx.base,part.path);
        if (file !== part.file || await fileStamp(file) !== part.stamp) throw Error('Target changed during operation: ' + part.path);
      }
      store.db.exec('COMMIT');
    } finally { store.db.close(); } // Closing rolls back any unfinished transaction.
    if (building) {
      await link(file,indexFile); // Atomic publication with exclusive destination.
      // POSIX can also flush the directory entry. Node cannot open NTFS directories this way.
      if (process.platform !== 'win32') {
        const parent = await open(dir,'r');
        try { await parent.sync(); } finally { await parent.close(); }
      }
    }
    return result;
  } finally { if (stage) await rm(stage,{recursive:true,force:true}); }
}
