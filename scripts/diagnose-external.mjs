// Disk-backed diagnosis of two arbitrarily ordered CSV snapshots.
// Each cached projection is immutable. The role (before/after) is assigned
// on read so yesterday's new snapshot can become today's baseline.
import {createHash} from 'node:crypto';
import {createReadStream, mkdirSync, mkdtempSync, readFileSync, renameSync,
  rmSync, statSync, writeFileSync, copyFileSync, writeSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {SpillStore, reader} from './spill.mjs';
import {open_diagnosis_projection, push_csv_chunk, finish_csv_stream, merge_disk_runs,
  new_diagnosis_merge, merge_diagnosis_row, finish_diagnosis_merge, diagnosis_balance}
  from '../_build/js/release/build/src/api/api.js';

async function digest(path) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(path)) hash.update(chunk);
  return hash.digest('hex');
}

async function project(file, options, cache, store) {
  if (!statSync(file).isFile()) throw Error('Expected a regular CSV file');
  const {keys, groups} = options;
  let id, dir, expected;
  if (cache) {
    expected = await digest(file);
    id = createHash('sha256').update(JSON.stringify(['mf-merge-v1', keys, groups, expected])).digest('hex');
    dir = join(cache, id);
    if (statSync(dir, {throwIfNoEntry:false})) {
      const metaPath = join(dir, 'index.json');
      if (statSync(metaPath).size > 4096) throw Error('Invalid cache metadata');
      const meta = JSON.parse(readFileSync(metaPath, 'utf8'));
      const path = join(dir, 'rows');
      if (meta.id !== id || !Number.isSafeInteger(meta.rows) || meta.rows < 0 ||
          !/^[0-9a-f]{64}$/.test(meta.hash) || meta.size !== statSync(path).size)
        throw Error('Invalid projection cache: ' + dir);
      return {...meta, path, hit:true};
    }
  }
  const decoder = new TextDecoder('utf-8', {fatal:true});
  const hash = createHash('sha256');
  const session = open_diagnosis_projection(file, JSON.stringify(keys), JSON.stringify(groups),
    Math.floor(store.budget / 16), (key, blank, group, lo, hi) => {
      // Array tokens are JSON, so none can contain literal tabs or line feeds.
      store.add(key + '\t' + Number(blank) + '\t' + group + '\t[' + lo + ',' + hi + ']');
    });
  for await (const chunk of createReadStream(file)) {
    hash.update(chunk);
    if (!push_csv_chunk(session, decoder.decode(chunk, {stream:true}))) break;
  }
  push_csv_chunk(session, decoder.decode());
  const report = JSON.parse(finish_csv_stream(session));
  if (!report.complete) throw Error(JSON.stringify(report.errors));
  if (cache && hash.digest('hex') !== expected) throw Error('Source changed during projection');
  const run = store.create(write => store.finish(write));
  if (cache) {
    const stage = mkdtempSync(join(cache, '.writing-'));
    try {
      copyFileSync(run.path, join(stage, 'rows'));
      writeFileSync(join(stage, 'index.json'), JSON.stringify({id, hash:run.hash,
        size:run.size, rows:report.rows}), {mode:0o600});
      try { renameSync(stage, dir); } catch (e) {
        if (!['ENOTEMPTY', 'EEXIST'].includes(e.code)) throw e;
      }
    } finally { rmSync(stage, {recursive:true, force:true}); }
  }
  return {...run, rows:report.rows, hit:false};
}

// Do not let a slow pipe accumulate an unbounded queue of JSON objects.
// Synchronous external merges cannot yield until the next run boundary.
function jsonLines() {
  let text = '';
  const wait = new Int32Array(new SharedArrayBuffer(4));
  function flush() {
    const bytes = Buffer.from(text);
    for (let i = 0; i < bytes.length;) {
      try {
        const n = writeSync(1, bytes, i, bytes.length - i);
        if (!n) throw Error('Short write to stdout');
        i += n;
      } catch (e) {
        if (e.code !== 'EAGAIN') throw e;
        Atomics.wait(wait, 0, 0, 2);
      }
    }
    text = '';
  }
  return {send(record) {
    text += JSON.stringify(record) + '\n';
    if (text.length >= 65536) flush();
  }, flush};
}

const categories = ['unchanged','missing','added','moved_out','moved_in','conflict_old','conflict_new'];

// Compact frequently repeated groups before the second external sort. All
// partial sums for a group sort ahead of its deferred missing-record details.
function ledger(store, options, stats, send) {
  const counts = new Map();
  let charge = 0;
  function flush() {
    for (const [group, tally] of counts) store.add(group + '\t0\t' + tally.join(','));
    counts.clear();
    charge = 0;
  }
  function count(group, kind) {
    let tally = counts.get(group);
    if (!tally) {
      if (charge >= store.budget / 4) flush();
      charge += 320 + group.length * 2;
      counts.set(group, tally = Array(7).fill(0));
    }
    tally[categories.indexOf(kind)]++;
  }
  function event(kind, key, a, left, b, right) {
    if (kind === 'missing') {
      stats.missing++;
      store.add(a + '\t1\t' + key + '\t' + left);
    } else if (kind === 'added') {
      stats.added++;
      send({type:kind,key:JSON.parse(key),group:JSON.parse(b),new_lines:JSON.parse(right)});
    } else if (kind === 'moved') {
      stats.moved++;
      send({type:kind,key:JSON.parse(key),old_group:JSON.parse(a),new_group:JSON.parse(b),
        old_lines:JSON.parse(left),new_lines:JSON.parse(right)});
    } else {
      stats.conflicts++;
      send({type:'conflict',key:JSON.parse(key),reason:kind,old_count:+left,new_count:+right});
    }
  }
  function finish() {
    flush();
    let active, totals, reason, n0 = 0, n1 = 0;
    function balance() {
      if (!active || reason) return;
      const result = JSON.parse(diagnosis_balance(active,...totals,options.min_loss,options.min_percent));
      if (result.alert) stats.alerts++;
      reason = result.reason;
      n0 += result.balance.old_count;
      n1 += result.balance.new_count;
      send({type:'balance',...result.balance,alert:result.alert});
    }
    store.finish(line => {
      const [group,kind,data,span] = line.split('\t');
      if (group !== active) {
        balance();
        active = group;
        totals = Array(7).fill(0);
        reason = undefined;
      }
      if (kind === '0') {
        data.split(',').forEach((n,i) => totals[i] += +n);
      } else {
        balance();
        send({type:'missing',key:JSON.parse(data),group:JSON.parse(group),old_lines:JSON.parse(span),reason});
      }
    });
    balance();
    if (n0 !== stats.old_rows || n1 !== stats.new_rows) throw Error('Group and snapshot row counts disagree');
  }
  return {count,event,finish};
}

function align(inputs, budget, groups) {
  const cursor = new_diagnosis_merge(groups.count, groups.event);
  const readers = [];
  try {
    for (const run of inputs) readers.push(reader(run, budget));
    merge_disk_runs(2, i => {
      const line = readers[i].next();
      return line && line + '\t' + i;
    }, line => {
      const [key,blank,group,span,side] = line.split('\t');
      merge_diagnosis_row(cursor,key,blank === '1',side === '1',group,span);
    });
    finish_diagnosis_merge(cursor);
  } finally {
    for (const input of readers) input.close();
  }
}

export async function diagnoseExternal(files, options, flags) {
  const size = flags.get('--memory-mib') ?? '4';
  if (!/^\d+$/.test(size) || +size < 1 || +size > 256) throw Error('Expected --memory-mib 1..256');
  const budget = +size * 1048576;
  const cache = flags.get('--cache-dir');
  const dir = flags.get('--temp-dir') ?? tmpdir();
  if (cache) mkdirSync(cache, {recursive:true,mode:0o700});
  const stores = [];
  function createStore() {
    const store = new SpillStore(dir,budget);
    stores.push(store);
    return store;
  }
  const cleanup = () => { for (const s of stores) s.close(); };
  const interrupt = () => { cleanup(); process.exit(130); };
  const terminate = () => { cleanup(); process.exit(143); };
  process.on('SIGINT', interrupt);
  process.on('SIGTERM', terminate);
  try {
    const inputs = [];
    let peak = 0, retained = 0;
    for (const path of files) {
      const store = createStore();
      try {
        const input = await project(path, options, cache, store);
        inputs.push(input);
        peak = Math.max(peak, retained + store.stats.peakTempBytes);
        retained += store.disk;
      } catch (error) { throw Error(path + ': ' + error.message); }
    }
    const output = jsonLines();
    const stats = {type:'summary',complete:true,old_rows:inputs[0].rows,new_rows:inputs[1].rows,
      missing:0,added:0,moved:0,conflicts:0,alerts:0,cache_hits:inputs.filter(r=>r.hit).length};
    const groupStore = createStore();
    const groups = ledger(groupStore,options,stats,output.send);
    align(inputs,budget,groups);
    groups.finish();
    stats.peak_temp_bytes = Math.max(peak,retained + groupStore.stats.peakTempBytes);
    stats.ok = !stats.missing && !stats.alerts && !stats.conflicts;
    output.send(stats);
    output.flush();
    return stats.ok ? 0 : 1;
  } finally {
    process.off('SIGINT', interrupt);
    process.off('SIGTERM', terminate);
    cleanup();
  }
}
