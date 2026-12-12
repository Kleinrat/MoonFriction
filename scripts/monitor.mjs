// One comparable-period window per calendar or business bucket. Keep only the
// accepted counts and file digests in memory; re-open the accepted reference
// for each comparison and verify that it did not change during the run.
import {createHash} from 'node:crypto';
import {link, mkdir, mkdtemp, readdir, realpath, rm, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {shape, name, columns, validatePlan, readRegular, relativePath} from './trace.mjs';
import {open_csv_trace, add_trace_csv, open_lookup_csv, monitor_csv_json, monitor_causes_json}
  from '../_build/js/release/build/src/api/api.js';

const MiB = 1048576;
const digest = value => createHash('sha256').update(value).digest('hex');
const label = frame => frame.date + '#' + frame.revision;
const asJSON = v => JSON.stringify(v);
const canonical = v => JSON.stringify(v, (_, x) =>
  x && typeof x==='object' && !Array.isArray(x)
    ? Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])) : x);
const within = (v, min, max) => Number.isSafeInteger(v) && v >= min && v <= max;

function validate(config) {
  shape(config,['tables','relationships','groups','cycle','identity','window','min_history',
    'min_drop','mad_multiplier','snapshots'],'Monitor plan');
  const {tables,relationships,groups,cycle,identity,window,min_history,min_drop,mad_multiplier,snapshots} = config;
  if (!['all','weekday','business'].includes(cycle) || !['stable','rotating'].includes(identity) ||
      !within(window,2,64) || !within(min_history,2,window) || !within(min_drop,1,2147483647) ||
      !within(mad_multiplier,0,100)) throw Error('Invalid cycle, identity, rolling window or volume threshold');
  if (!Array.isArray(tables) || !tables.length || !Array.isArray(snapshots) ||
      !snapshots.length || snapshots.length > 1000) throw Error('Expected tables and 1..1000 ordered deliveries');
  columns(groups, 'Primary groups');
  for (const table of tables) shape(table,['name','keys'],'Table');
  validatePlan({tables:tables.map(t=>({...t,before:'before.csv',after:'after.csv'})),relationships});
  let prior;
  const buckets = new Set();
  for (const frame of snapshots) {
    shape(frame,cycle==='business' ? ['date','revision','period','files'] : ['date','revision','files'],'Delivery');
    const {date,revision,files} = frame;
    if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date) || date.startsWith('0000') ||
        !Number.isFinite(Date.parse(date)) || new Date(date).toISOString().slice(0,10)!==date ||
        (prior && date<prior.date) || !within(revision,0,999) ||
        revision!==(prior?.date===date ? prior.revision+1 : 0))
      throw Error('Expected chronological ISO dates and consecutive revisions starting at zero');
    if (cycle==='business') {
      name(frame.period,'Business period');
      if (prior?.date===date && prior.period!==frame.period) throw Error('A revision must keep its business period');
    }
    shape(files,tables.map(t=>t.name),'Snapshot files');
    for (const file of Object.values(files)) relativePath(file,'Snapshot file');
    buckets.add(bucket(cycle,frame));
    prior=frame;
  }
  if (buckets.size>64) throw Error('At most 64 distinct comparable periods');
}

function bucket(cycle, frame) {
  if (cycle==='weekday') return 'weekday-'+(new Date(frame.date).getUTCDay() || 7);
  return cycle==='business' ? frame.period : 'all';
}

async function load(base, file) {
  const absolute = await realpath(path.resolve(base,file));
  const rel = path.relative(base,absolute);
  if (rel==='..'||rel.startsWith('..'+path.sep)||path.isAbsolute(rel)) throw Error('CSV escapes monitor directory: '+file);
  const bytes = await readRegular(absolute,16*MiB,file).catch(error=>{
    if (error.message.includes('at most')) throw Error(error.message+'. For large CSVs use csv monitor PLAN.json --external');
    throw error;
  });
  try {
    const text = new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes);
    return {csv:open_lookup_csv(file,text),sha:digest(bytes),bytes:bytes.length};
  } catch (e) { throw Error(file+': '+e.message); }
}

async function compare(base, policy, frame, history, active) {
  const session = open_csv_trace(), hashes = [];
  const reference = history.at(-1);
  let size = 0;
  for (const {name} of policy.tables) {
    const now = await load(base,frame.files[name]);
    const old = reference ? await load(base,reference.frame.files[name]) : now;
    if (reference && reference.hashes[hashes.length] !== old.sha) throw Error('Reference CSV changed during replay');
    size+=now.bytes+old.bytes;
    if (size>64*MiB) throw Error('Snapshot pair exceeds 64 MiB. Use --external');
    add_trace_csv(session, old.csv);
    add_trace_csv(session, now.csv);
    hashes.push(now.sha);
  }
  const watch = [...active.values()].filter(v=>v[0]==='reference').map(([,relationship,key])=>({relationship,key}));
  const options = {...policy,watch,stable_keys:policy.identity==='stable',history:history.map(h=>h.sample)};
  const raw = monitor_csv_json(session,asJSON(options));
  if (raw.length>32*MiB) throw Error('Detailed comparison exceeds monitor report budget. Use --external');
  const answer = JSON.parse(raw);
  if (!answer.complete) throw Error(label(frame)+' '+answer.message);
  return {...answer, hashes};
}

// Track actual issue identities, not only a daily boolean or the number of
// affected rows. A different missing key cannot silently close a prior batch.
function issues(step) {
  const result = new Map();
  function add(kind,...fields) {
    const issue = [kind,...fields];
    result.set(asJSON(issue),issue);
  }
  if (step.volume.total?.alert) add('volume_total');
  for (const d of step.volume.drops) add('volume_group',d.group);
  for (const r of step.missing) add('missing',r.key);
  for (const t of step.trace.tables) for (const c of t.conflicts) add('conflict',t.table,c.key);
  for (const [i,r] of step.trace.relationships.entries()) {
    for (const f of r.findings) if (['missing','ambiguous'].includes(f.new_status))
      add('reference',i,f.key);
  }
  for (const {watch} of step.unverified) add('reference',watch.relationship,watch.key);
  return result;
}

export function deliveryStatus(current,prior,ready,recurring,resolved) {
  return !current ? (prior ? 'recovered' : ready ? 'normal' : 'warming_up') :
    recurring ? 'recurring' :
    resolved && current<prior ? 'partial_recovery' :
    prior ? 'ongoing' : 'alert';
}

function update(state, frame, answer) {
  const step = answer.report, current = issues(step), prior = state.active;
  if (answer.ok !== (current.size===0)) throw Error('Monitor issue ledger and MoonBit verdict disagree');
  const hidden = [];
  for (const c of step.trace.tables[0].conflicts) {
    const id=asJSON(['missing',c.key]);
    if (prior.has(id)) {
      current.set(id,prior.get(id));
      hidden.push(c.key);
    }
  }
  const resolved = [], recurring = [], opened = [];
  for (const [id, issue] of prior) if (!current.has(id)) resolved.push(issue);
  for (const [id, issue] of current) {
    if (prior.has(id)) continue;
    if (state.lastSeen.has(id)) recurring.push({issue,previous:state.lastSeen.get(id)});
    else opened.push(issue);
  }
  const status=deliveryStatus(current.size,prior.size,step.volume.ready,recurring.length,resolved.length);
  const stamp = label(frame);
  for (const id of current.keys()) state.lastSeen.set(id,stamp);
  state.active=current;
  const affected = step.trace.roots.filter(r=>r.affected.length);
  const relationships = step.trace.relationships.map(r=>({...r,
    findings:r.findings.filter(f=>['missing','ambiguous'].includes(f.new_status))}));
  return {delivery:stamp,status,ok:answer.ok,rows:step.sample.total,volume:step.volume,
    unverified_references:step.unverified,unverified_missing_keys:hidden,
    missing:step.missing,missing_sequences:step.missing_sequences,
    active_count:current.size,opened,resolved,recurring,
    tables:step.trace.tables,relationships,affected};
}

// Use the complete aggregate evidence, even when an external report contains
// only a handful of example keys. This is explanatory, not a second verdict.
function explain(row,policy,evidence) {
  const primary=row.tables[0];
  const count=k=>row.counts?.[k]??row[k].length;
  const conflicts=reason=>row.tables.reduce((n,t)=>n+t.conflicts.filter(c=>c.reason===reason).length,0);
  const links=reason=>row.relationships.reduce((n,r)=>n+(r.finding_counts
    ? r.finding_counts[reason]??0 : r.findings.filter(f=>f.reason===reason).length),0);
  const facts={
    stable_keys:policy.identity==='stable',has_baseline:row.baseline.length>0,
    volume_ready:row.volume.ready,total_drop:!!row.volume.total?.alert,
    examples_truncated:!!row.examples_truncated,
    old_rows:primary.old_rows,rows:row.rows,added:primary.added,
    missing:count('missing'),missing_sequences:count('missing_sequences'),
    disappeared_keys:evidence.disappeared_keys??row.missing.filter(r=>r.reason==='group_disappeared').length,
    all_keys_missing_groups:evidence.all_keys_missing_groups,moved_keys:evidence.moved_keys,
    volume_drops:row.counts?.volume_drops??row.volume.drops.length,
    empty_groups:evidence.empty_groups??row.volume.drops.filter(d=>d.observed===0).length,
    blank_keys:evidence.blank_keys??conflicts('empty_key'),
    duplicate_keys:evidence.duplicate_keys??conflicts('duplicate_key'),
    target_removed:links('target_removed'),source_added:links('source_added'),
    reference_changed:links('reference_changed'),already_missing:links('already_missing'),
    ambiguous_target:links('ambiguous_target'),
    potential_rows:row.tables.reduce((n,t)=>n+t.potential_affected_rows,0),
    unverified_references:count('unverified_references'),unverified_missing_keys:count('unverified_missing_keys'),
    active_count:row.active_count,resolved:count('resolved'),recurring:count('recurring')
  };
  const answer=JSON.parse(monitor_causes_json(asJSON(facts)));
  if (!answer.complete) throw Error(row.delivery+' '+answer.message);
  return answer.report;
}

// Immutable receipts store the input fingerprints, not a cached verdict.
// Replaying an old record re-runs the rules. link() never replaces a ledger entry.
async function receipts(dir, items, pin) {
  await mkdir(dir,{recursive:true,mode:0o700});
  const entries = (await readdir(dir)).filter(n=>/^delivery-\d{4}\.json$/.test(n)).sort();
  if (entries.length>items.length) throw Error('Monitor history cannot be shortened');
  const file = i=>'delivery-'+String(i+1).padStart(4,'0')+'.json';
  for (let i=0; i<entries.length; i++) {
    if (entries[i]!==file(i) ||
        !(await readRegular(path.join(dir,file(i)),2*MiB,file(i))).equals(Buffer.from(items[i])))
      throw Error('History mismatch at '+file(i)+'. Append a revision instead of rewriting a prior delivery.');
  }
  if (pin && (!entries.length || digest(items[entries.length-1])!==pin))
    throw Error('Stored history does not match trusted history digest');
  if (entries.length===items.length) return;
  const stage = await mkdtemp(path.join(dir,'.incoming-'));
  try {
    for (let i=entries.length; i<items.length; i++) {
      const tmp = path.join(stage,file(i));
      await writeFile(tmp,items[i],{flag:'wx',mode:0o600});
      await link(tmp,path.join(dir,file(i)));
    }
  } finally { await rm(stage,{recursive:true,force:true}); }
}

// Resolve the longest existing prefix, including aliases of missing children.
async function directoryTarget(dir) {
  const file=path.resolve(dir);
  try { return await realpath(file); }
  catch (error) {
    if (error.code!=='ENOENT' || file===path.dirname(file)) throw error;
    return path.join(await directoryTarget(path.dirname(file)),path.basename(file));
  }
}

export async function monitorCsv(args) {
  let options;
  if (args.includes('--external')) {
    const {diskOptions}=await import('./disk-csv.mjs');
    options=diskOptions(args);
    args=options.args;
  }
  const [input,...flags] = args;
  if (!input || input.startsWith('--')) throw Error('Usage: csv monitor PLAN.json [--external [--state-dir DIR [--row-delta [--changes FILE --expect-changes SHA256]]]] [--memory-mib N] [--temp-dir DIR] [--history DIR] [--expect-history SHA256] [--fail-on-history]');
  let dir, pin, stateDir, changes, expectChanges, rowDelta=false, strict=false;
  for (let i=0; i<flags.length; i++) {
    if (flags[i]==='--history' && !dir && flags[i+1] && !flags[i+1].startsWith('--')) dir=flags[++i];
    else if (flags[i]==='--state-dir' && options && !stateDir && flags[i+1] && !flags[i+1].startsWith('--')) stateDir=flags[++i];
    else if (flags[i]==='--expect-history' && !pin && /^[a-f0-9]{64}$/.test(flags[i+1]??'')) pin=flags[++i];
    else if (flags[i]==='--row-delta' && !rowDelta) rowDelta=true;
    else if (flags[i]==='--changes' && !changes && flags[i+1] && !flags[i+1].startsWith('--')) changes=flags[++i];
    else if (flags[i]==='--expect-changes' && !expectChanges && /^[a-f0-9]{64}$/.test(flags[i+1]??'')) expectChanges=flags[++i];
    else if (flags[i]==='--fail-on-history' && !strict) strict=true;
    else throw Error('Unexpected or repeated monitor option: '+flags[i]);
  }
  if (rowDelta && !stateDir) throw Error('--row-delta requires --external --state-dir DIR');
  if ((changes||expectChanges) && !(rowDelta && changes && expectChanges))
    throw Error('Supply --row-delta, --changes FILE and --expect-changes SHA256 together');
  if (pin && !dir) throw Error('--expect-history requires --history');
  if (stateDir && dir) {
    const rel=path.relative(await directoryTarget(stateDir),await directoryTarget(dir));
    if (!path.isAbsolute(rel) && rel!=='..' && !rel.startsWith('..'+path.sep))
      throw Error('Keep --history outside --state-dir');
  }
  const plan = await realpath(input), base = path.dirname(plan);
  const config = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(await readRegular(plan,MiB,'Monitor plan')));
  validate(config);
  if (options) {
    const {withDiskMonitor}=await import('./monitor-external.mjs');
    const {snapshots,...policy}=config;
    return withDiskMonitor({...options,stateDir,rowDelta,changes,expectChanges,frameCount:snapshots.length,policyHash:digest(canonical(policy))},
      disk=>replay(base,config,dir,pin,strict,disk));
  }
  return replay(base,config,dir,pin,strict);
}

// All engines share the chronology, accepted windows and receipt chain.
async function replay(base,config,dir,pin,strict,disk) {
  const {snapshots,...policy}=config, policyHash=digest(canonical(policy));
  const timeline=[], states=new Map(), ledger=[];
  const receipt=(previous,frame,input_sha256)=>canonical({
    format:'moonfriction.history.v1',policy_sha256:policyHash,previous,frame,input_sha256
  })+'\n';
  let {previous,flagged}=disk ? await disk.restore(base,config,states,ledger,receipt,digest)
    : {previous:null,flagged:0};
  let outputBytes=0,storedPartitions=0;
  for (const frame of snapshots.slice(ledger.length)) {
    const lane=bucket(config.cycle,frame);
    if (!states.has(lane)) states.set(lane,{id:states.size,history:[],active:new Map(),lastSeen:new Map(),activeCount:0});
    const state=states.get(lane), history=state.history;
    // All revisions of one date are scored against earlier dates, even if
    // the original was clean. Only the latest clean version may occupy a slot.
    if (history.at(-1)?.frame.date===frame.date) {
      const prior=history.pop();
      if (!disk) storedPartitions-=prior.sample.partitions.length;
    }
    const peers=history.slice(-config.window);
    const answer=disk ? await disk.compare(base,policy,frame,peers,state) :
      await compare(base,policy,frame,peers,state.active);
    const row=disk ? answer.row : update(state,frame,answer);
    state.activeCount=row.active_count;
    row.period=lane;
    row.baseline=peers.map(h=>label(h.frame));
    row.input_sha256=answer.hashes;
    row.causes=explain(row,policy,answer);
    if (disk) disk.write(row);
    else {
      outputBytes+=Buffer.byteLength(asJSON(row));
      if (outputBytes>32*MiB) throw Error('Timeline exceeds 32 MiB. Use --external or reduce the groups.');
      timeline.push(row);
    }
    if (answer.ok) {
      const sample=disk ? answer.sample : answer.report.sample;
      history.push({frame,hashes:answer.hashes,sample,rowClean:answer.rowClean});
      if (!disk) storedPartitions+=sample.partitions.length;
      // Keep the displaced peer until we know there is no revision for this date.
      if (history.length>config.window+1) {
        const expired=history.shift();
        if (!disk) storedPartitions-=expired.sample.partitions.length;
      }
      if (storedPartitions>100000) throw Error('History exceeds 100000 stored partition counts. Use --external');
    } else flagged++;
    if (disk) disk.prune(states);
    const entry=receipt(previous,frame,answer.hashes);
    ledger.push(entry);
    previous=digest(entry);
  }
  if (disk) disk.save(states,ledger,flagged);
  if (dir) await receipts(dir,ledger,pin);
  const open_periods=[...states].filter(([,s])=>s.activeCount).map(([period,s])=>({period,active:s.activeCount}));
  const ok=!open_periods.length && (!strict || !flagged);
  const summary={ok,complete:true,history_sha256:previous,fail_on_history:strict,
    deliveries:snapshots.length,flagged_deliveries:flagged,open_periods};
  if (disk) return disk.emit(summary);
  return {report:{...summary,timeline},exitCode:ok?0:1};
}
