// Only marshal inputs and project public results. All expected values live in Python.
import {createInterface} from 'node:readline';
import {mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {monitorCsv} from './monitor.mjs';
import {loadBundle} from './cli.mjs';
import {validate_json, open_csv_normalizer, push_csv_chunk, finish_csv_stream}
  from '../_build/js/release/build/src/api/api.js';

const dirs = Array.from({length: 4}, () => mkdtempSync(join(process.argv[2], 'worker-')));
const save = (dir, file, data) => {
  const path = join(dir, file);
  writeFileSync(path, data);
  return path;
};

async function monitor({policy, frames}, dir) {
  const snapshots = frames.map(({csv, ...frame}, i) => {
    const file = i + '.csv';
    save(dir, file, csv);
    return {...frame, files: {p:file}};
  });
  const plan = {...policy, snapshots, tables:[{name:'p', keys:['id']}], groups:['grp'], relationships:[]};
  const {report, exitCode} = await monitorCsv([save(dir, 'plan.json', JSON.stringify(plan))]);
  return {ok:report.ok, exitCode, flagged:report.flagged_deliveries,
    timeline: report.timeline.map(r=>({
      delivery:r.delivery, period:r.period, baseline:r.baseline, rows:r.rows,
      ready:r.volume.ready, total:r.volume.total ? [r.volume.total.median, r.volume.total.mad, r.volume.total.alert] : null,
      drops:r.volume.drops.map(d=>d.group[0]).sort(),
      missing:r.missing.map(m=>m.key[0]).sort(),
      status:r.status, ok:r.ok, active:r.active_count,
      opened:r.opened.length, resolved:r.resolved.length, recurring:r.recurring.length,
    }))};
}

async function csvCase({encoding, dialect, data, chunk, width}, dir) {
  const bytes = Buffer.from(data, 'base64');
  save(dir, 'x.csv', bytes);
  const fields = Array.from({length:width}, (_, i)=>({name:'c'+i,type:'string'}));
  const descriptor = {resources:[{name:'x', path:'x.csv', encoding, dialect, schema:{fields}}]};
  let report;
  try {
    ({report} = await loadBundle(save(dir,'datapackage.json',JSON.stringify(descriptor))));
  } catch (e) {
    if (e.code === 'ERR_ENCODING_INVALID_ENCODED_DATA') return {ok:false, error:'encoding'};
    throw e;
  }
  const decoder = new TextDecoder(encoding, {fatal:true});
  const rows = [];
  const stream = open_csv_normalizer('x.csv', JSON.stringify(dialect), row=>rows.push(row));
  let ok = true;
  for (let i=0; ok && i<bytes.length; i+=chunk) {
    ok = push_csv_chunk(stream, decoder.decode(bytes.subarray(i,i+chunk), {stream:true}));
  }
  if (ok) push_csv_chunk(stream, decoder.decode());
  const end = JSON.parse(finish_csv_stream(stream));
  return {ok:report.ok, stream:end.ok, ...(end.ok ? {csv:rows.join(''), records:end.records} :
    {error:end.errors[0].code})};
}

async function evaluate({kind, input}, dir) {
  if (kind === 'monitor') return monitor(input, dir);
  if (kind === 'csv') return csvCase(input, dir);
  const result = JSON.parse(validate_json(JSON.stringify(input)));
  return {ok:result.ok, errors:result.errors.map(e=>[e.resource,e.row,e.field,e.code])};
}

try {
  for await (const line of createInterface({input:process.stdin})) {
    const batch = JSON.parse(line), out = [];
    for (let i=0; i<batch.length; i+=dirs.length) {
      out.push(...await Promise.all(batch.slice(i, i+dirs.length).map((job,j)=>
        evaluate(job, dirs[j]).catch(e=>({exception:e.stack})))));
    }
    console.log(JSON.stringify(out));
  }
} finally {
  for (const dir of dirs) rmSync(dir,{recursive:true,force:true});
}
