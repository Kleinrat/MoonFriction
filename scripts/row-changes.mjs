// A producer can sign or otherwise attest the output SHA-256 out of band.
// The pin commits to the actual changed values, not just a file name.
import {createHash} from 'node:crypto';
import {open, realpath} from 'node:fs/promises';
import {readRegular, shape, columns} from './trace.mjs';
import {diffBlocks} from './row-blocks.mjs';
import {row_change_limit} from '../_build/js/release/build/src/api/api.js';

const format='moonfriction.row-changes.v1';
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
const limit=16*1024*1024;
const digest=v=>typeof v==='string' && /^[0-9a-f]{64}$/.test(v);
const natural=v=>Number.isSafeInteger(v) && v>=0 && v<=2147483647;
const encoded=r=>JSON.stringify(r)+'\n';

export async function changesCsv(args) {
  if (args.length!==4 || args[0]!=='create')
    throw Error('Usage: csv delta create BEFORE.csv AFTER.csv OUTPUT.json');
  const [,left,right,dest]=args;
  const changes=[];
  let header, bytes=0;
  const summary=await diffBlocks(await realpath(left),await realpath(right),{
    memoryMiB:1,validateBefore:true,
    onHeader(h) { header=h; },
    onChange(id,before,after) {
      const change={id,before,after};
      bytes+=Buffer.byteLength(encoded(change));
      if (bytes>limit) throw Error('Change set exceeds 16 MiB. Use full replay.');
      changes.push(change);
    }
  });
  if (summary.fallback) throw Error('Use ordinary snapshot replay: '+summary.fallback);
  const data=encoded({format,header,summary,changes});
  if (Buffer.byteLength(data)>limit) throw Error('Change set exceeds 16 MiB. Use full replay.');
  const file=await open(dest,'wx',0o600);
  try { await file.writeFile(data); await file.sync(); } finally { await file.close(); }
  return {report:{ok:true,complete:true,sha256:hash(data),...summary},exitCode:0};
}

export async function readChanges(file,pin) {
  const bytes=await readRegular(file,limit,'Producer change set');
  if (hash(bytes)!==pin) throw Error('Change set does not match trusted SHA-256');
  const patch=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
  shape(patch,['format','header','summary','changes'],'Change set');
  const {header,summary:s,changes}=patch;
  columns(header,'Delta header');
  shape(s,['fallback','before_sha256','after_sha256','old_rows','new_rows','old_root','new_root',
    'skipped_blocks','parsed_blocks','changed_rows'],'Delta summary');
  if (patch.format!==format || s.fallback!==null || !Array.isArray(changes) ||
      s.changed_rows!==changes.length || ![s.old_rows,s.new_rows,s.skipped_blocks,s.parsed_blocks].every(natural) ||
      changes.length>row_change_limit(s.old_rows) || Math.abs(s.new_rows-s.old_rows)>changes.length ||
      ![s.old_root,s.new_root,s.before_sha256,s.after_sha256].every(digest))
    throw Error('Malformed change set summary');
  let last=0,net=0;
  function check(row,exists) {
    if (!exists && row===null) return;
    shape(row,['cells','lo','hi'],'Delta row');
    if (!exists || !Array.isArray(row.cells) || row.cells.length!==header.length ||
        row.cells.some(c=>typeof c!=='string') || !natural(row.lo) || !natural(row.hi) ||
        row.lo<2 || row.lo>row.hi) throw Error('Malformed delta cells or row range');
  }
  for (const entry of changes) {
    shape(entry,['id','before','after'],'Delta entry');
    const {id,before,after}=entry;
    if (!natural(id) || id<=last || id>Math.max(s.old_rows,s.new_rows)) throw Error('Invalid delta position');
    check(before,id<=s.old_rows);
    check(after,id<=s.new_rows);
    net+=Number(!before)-Number(!after);
    last=id;
  }
  if (s.old_rows+net!==s.new_rows) throw Error('Incomplete delta tail');
  return patch;
}
