import {createReadStream} from 'node:fs';
import {createHash} from 'node:crypto';
import {tmpdir} from 'node:os';
import {SpillStore} from './spill.mjs';
import {open_disk_plan_with_patterns, disk_plan_info, disk_plan_warnings, open_disk_csv, push_csv_chunk, finish_csv_stream,
  new_disk_cursor, scan_disk_line} from '../_build/js/release/build/src/api/api.js';

export function externalOptions(args) {
  const values = new Map();
  let compatFrictionless, referenceFrictionless = false;
  for (let i = 0; i < args.length;) {
    if (['--strict', '--compat-frictionless', '--reference-frictionless'].includes(args[i])) {
      if (compatFrictionless !== undefined) throw Error('Repeated or conflicting field policy');
      referenceFrictionless = args[i] === '--reference-frictionless';
      compatFrictionless = args[i++] !== '--strict';
      continue;
    }
    if (!['--pattern-mode','--memory-mib','--temp-dir','--max-errors'].includes(args[i]) || !args[i+1] ||
        args[i+1].startsWith('--') || values.has(args[i])) throw Error('Invalid external validation options');
    values.set(args[i], args[i+1]);
    i += 2;
  }
  function integer(flag, fallback, min, max) {
    const raw = values.get(flag) ?? String(fallback);
    if (!/^\d+$/.test(raw) || +raw < min || +raw > max) throw Error('Invalid ' + flag);
    return +raw;
  }
  const patternMode = values.get('--pattern-mode');
  if (patternMode !== undefined && !['xsd', 'python'].includes(patternMode)) throw Error('Expected --pattern-mode xsd or python');
  return {patternMode, referenceFrictionless, compatFrictionless: compatFrictionless ?? true, budget: integer('--memory-mib', 4, 1, 256) * 1048576,
    limit: integer('--max-errors', 100, 0, 1000000), parent: values.get('--temp-dir') ?? tmpdir()};
}

// Keep a bounded sample per rule, as final eligibility depends on field errors
// discovered even in the last shard. The count includes all eligible diagnostics.
function diagnostics(rules, limit) {
  const groups = new Map(), invalid = new Set();
  return {
    add(id, e) {
      const rule = rules[id];
      if (!rule || rule.code === 'unique') invalid.add(e.resource);
      const key = id < 0 ? e.resource : id;
      let group = groups.get(key);
      if (!group) { group = {id,count:0,samples:[]}; groups.set(key,group); }
      group.count++;
      if (group.samples.length < limit) group.samples.push(e);
    },
    finish() {
      let count = 0;
      const errors = [];
      for (const group of groups.values()) {
        const rule = rules[group.id];
        if (rule && rule.code !== 'unique' && (invalid.has(rule.resource) || invalid.has(rule.target))) continue;
        count += group.count;
        for (const e of group.samples) if (errors.length < limit) errors.push(e);
      }
      return {ok:count === 0,complete:true,error_count:count,errors};
    }
  };
}

export async function validateExternal(prepared, {budget,limit,parent,patternMode,compatFrictionless = true, referenceFrictionless = false}, containedFile) {
  const {manifest, base, descriptor, text} = prepared;
  const fields = referenceFrictionless ? 'reference' : compatFrictionless ? 'frictionless' : 'strict';
  const plan = open_disk_plan_with_patterns(text, fields, patternMode ?? '');
  const info = JSON.parse(disk_plan_info(plan));
  if (!info.ok) return {...info,complete:false};
  const paths = [];
  const warnings = () => JSON.parse(disk_plan_warnings(plan, JSON.stringify(paths)));
  const scanned = [];
  const findings = diagnostics(info.rules, limit);
  const store = new SpillStore(parent, budget);
  const interrupt = () => { store.close(); process.exit(130); };
  const terminate = () => { store.close(); process.exit(143); };
  process.once('SIGINT', interrupt);
  process.once('SIGTERM', terminate);
  try {
    for (const [index, resource] of manifest.resources.entries()) {
      if (resource.location !== 'local') throw Error('External validation requires local CSV paths: ' + resource.name);
      let rows = 0, bytesRead = 0;
      const dialect = JSON.stringify(descriptor.resources[index].dialect ?? {});
      const [algorithm, expected] = resource.hash?.includes(':') ? resource.hash.split(':') : ['md5', resource.hash];
      const hash = expected && createHash(algorithm);
      for (const relative of resource.paths) {
        const {file} = await containedFile(base, relative);
        const fileId = paths.push(relative) - 1;
        const session = open_disk_csv(plan, index, fileId, rows, dialect, Math.floor(budget / 4),
          line => store.add(line), (rule, json, startLine, endLine) => {
            findings.add(rule, {...JSON.parse(json),source:{path:relative,startLine,endLine}});
          });
        const decoder = prepared.tableDecoder(resource.encoding, relative);
        for await (const chunk of createReadStream(file)) {
          bytesRead += chunk.length;
          if (hash) hash.update(chunk);
          if (!push_csv_chunk(session, decoder.decode(chunk,{stream:true}))) break;
        }
        if (push_csv_chunk(session,'')) push_csv_chunk(session,decoder.decode());
        const part = JSON.parse(finish_csv_stream(session));
        if (!part.complete) {
          for (const e of part.errors) {
            if (e.row > 0) e.row += rows;
            if (e.source) e.source.path = relative;
          }
          return {...part, ...warnings()};
        }
        rows += part.rows;
        if (rows > 2147483647) throw Error('Too many logical rows in resource ' + resource.name);
      }
      if (resource.bytes !== undefined && resource.bytes !== bytesRead) throw Error('Resource size mismatch: ' + resource.name);
      if (hash && hash.digest('hex') !== expected.toLowerCase()) throw Error('Resource checksum mismatch: ' + resource.name);
      scanned.push({name:resource.name,rows});
    }
    const cursor = new_disk_cursor();
    function location(value) {
      const {row,file,start_line:startLine,end_line:endLine} = JSON.parse(value);
      return {row,source:{path:paths[file],startLine,endLine}};
    }
    function keyError(id, value, previous) {
      const {code,resource,field} = info.rules[id];
      const e = {code,resource,field,...location(value)};
      e.message = code === 'foreign-key' ? 'No matching referenced row' :
        code === 'unique' ? 'Duplicate logical value' : 'Duplicate primary key';
      if (code === 'primary-key-duplicate') e.firstOccurrence = location(previous).source;
      findings.add(id, e);
    }
    store.finish(line => scan_disk_line(cursor, line, keyError));
    return {...findings.finish(), ...warnings(), resources:scanned, stats:store.stats};
  } finally {
    process.removeListener('SIGTERM', terminate);
    process.removeListener('SIGINT', interrupt);
    store.close();
  }
}
