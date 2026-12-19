// The host validates the trace plan and opens local files; graph and attribution
// are implemented in the MoonBit core.
import {readFile, realpath, stat} from 'node:fs/promises';
import {parsePlan} from './strict-plan.mjs';
import path from 'node:path';
import {
  open_lookup_csv, open_projected_lookup_csv, safe_resource_path, open_csv_trace, add_trace_csv, trace_csv_json, lineage_csv_json,
} from '../_build/js/release/build/src/api/api.js';

const MAX_FILE = 16 * 1024 * 1024;
const MAX_PLAN = 1024 * 1024;
const MAX_TOTAL_CSV = 64 * 1024 * 1024;
const decode = (bytes, preserveBOM = false) =>
  new TextDecoder('utf-8', {fatal: true, ignoreBOM: preserveBOM}).decode(bytes);

export function shape(object, keys, label) {
  if (!object || typeof object !== 'object' || Array.isArray(object) ||
      Object.keys(object).length !== keys.length ||
      !keys.every(key => Object.hasOwn(object, key))) {
    throw Error(label + ': expected exactly the fields ' + keys.join(', '));
  }
}

export function name(value, label) {
  if (typeof value !== 'string' || !value.trim()) {
    throw Error(label + ': expected a nonempty string');
  }
}

export function columns(value, label) {
  if (!Array.isArray(value) || !value.length || new Set(value).size !== value.length) {
    throw Error(label + ': expected nonempty, unique column names');
  }
  for (const item of value) name(item, label);
}

export function relativePath(value, label) {
  name(value, label);
  if (!safe_resource_path(value) || path.isAbsolute(value) ||
      /[\\\x00-\x1f\x7f]/.test(value)) {
    throw Error(label + ': expected a contained local relative POSIX path: ' + value);
  }
  if (process.platform === 'win32' &&
      value.split('/').some(part => part !== '.' && part !== '' && (/[<:>"|?*]/.test(part) || /[. ]$/.test(part) ||
        /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i.test(part)))) {
    throw Error(label + ': relative path is not valid on Windows: ' + value);
  }
}

export function validatePlan(plan) {
  shape(plan, ['tables', 'relationships'], 'Plan');
  if (!Array.isArray(plan.tables) || !plan.tables.length || !Array.isArray(plan.relationships)) {
    throw Error('Plan must declare at least one table and an array of relationships');
  }
  if (plan.tables.length > 256 || plan.relationships.length > 1024) {
    throw Error('CSV trace supports at most 256 tables and 1024 relationships');
  }
  const tables = new Map();
  for (const table of plan.tables) {
    shape(table, ['name', 'before', 'after', 'keys'], 'Table');
    name(table.name, 'Table name');
    if (tables.has(table.name)) throw Error('Repeated table name: ' + table.name);
    relativePath(table.before, table.name + ' before');
    relativePath(table.after, table.name + ' after');
    columns(table.keys, table.name + ' keys');
    tables.set(table.name, table);
  }
  const relationships = new Set();
  for (const rel of plan.relationships) {
    shape(rel, ['parent', 'child', 'references'], 'Relationship');
    name(rel.parent, 'Parent table');
    name(rel.child, 'Child table');
    columns(rel.references, 'Reference columns');
    if (!tables.has(rel.parent) || !tables.has(rel.child)) {
      throw Error('Unknown table in relationship: ' + rel.parent + ' -> ' + rel.child);
    }
    if (rel.references.length !== tables.get(rel.parent).keys.length) {
      throw Error('Reference columns must match parent key arity: ' + rel.parent + ' -> ' + rel.child);
    }
    const id = JSON.stringify([rel.parent, rel.child, rel.references]);
    if (relationships.has(id)) throw Error('Repeated relationship: ' + id);
    relationships.add(id);
  }
}

export async function readRegular(file, max, label) {
  const info = await stat(file);
  if (!info.isFile() || info.size > max) {
    throw Error(label + ': expected a regular file of at most ' + max + ' bytes');
  }
  const bytes = await readFile(file);
  if (bytes.length > max) throw Error(label + ': input exceeds size limit');
  return bytes;
}

function validateLineage(plan) {
  shape(plan, ['tables', 'relationships', 'mappings'], 'Lineage plan');
  validatePlan({tables: plan.tables, relationships: plan.relationships});
  if (!Array.isArray(plan.mappings) || !plan.mappings.length || plan.mappings.length > 1024) {
    throw Error('CSV lineage requires 1 to 1024 mappings');
  }
  const seen = new Set();
  for (const m of plan.mappings) {
    shape(m, ['relationship_index', 'source', 'target', 'mode'], 'Field mapping');
    if (!Number.isSafeInteger(m.relationship_index) || m.relationship_index < 0 ||
        m.relationship_index >= plan.relationships.length) {
      throw Error('Expected a valid zero-based relationship_index');
    }
    name(m.source, 'Source field');
    name(m.target, 'Target field');
    const key = JSON.stringify([m.relationship_index, m.source, m.target]);
    if (seen.has(key)) throw Error('Repeated field mapping');
    seen.add(key);
    if (!['copy', 'dependency'].includes(m.mode)) throw Error('Expected copy or dependency mode');
  }
}

export const traceCsv = args => runGraph(args, false);
export const lineageCsv = args => runGraph(args, true);

// Byte caps alone permit millions of empty rows or fields to be materialized
// before the graph sees them. Count unquoted separators first. Doubled quotes
// toggle twice, and CRLF is one boundary. MoonBit still validates CSV syntax.
function chargeLineageInput(bytes, budget, visits, projected) {
  let quoted = false, rows = 0, fields = 0, width = 1;
  function finishRow() {
    fields += Math.min(width, projected);
    width = 1;
    rows++;
  }
  for (let i = 0; i < bytes.length; i++) {
    const c = bytes[i];
    if (c === 34) quoted = !quoted;
    else if (!quoted && c === 44) {
      if (++width > 4096) throw Error('CSV lineage exceeds the 4096 column limit');
    } else if (!quoted && (c === 10 || c === 13)) {
      finishRow();
      if (c === 13 && bytes[i+1] === 10) i++;
    }
  }
  if (bytes.length && bytes.at(-1) !== 10 && bytes.at(-1) !== 13) finishRow();
  budget.fields -= fields;
  budget.scans -= Math.max(0,rows-1) * visits;
  if (budget.fields < 0) throw Error('CSV lineage exceeds the 4194304 input cell limit');
  if (budget.scans < 0) throw Error('CSV lineage exceeds the 1000000 cumulative row-scan limit');
}

async function runGraph(args, lineage) {
  const external = args.includes('--external');
  let options;
  if (external) {
    const {diskOptions} = await import('./disk-csv.mjs');
    options = diskOptions(args);
    if (lineage) options = (await import('./lineage-external.mjs')).lineageOptions(options);
    args = options.args;
  }
  if (args.length !== 1 || !args[0] || args[0].startsWith('--')) {
    throw Error(lineage ? 'Usage: csv lineage PLAN.json' : 'Usage: csv trace PLAN.json');
  }
  const manifest = await realpath(args[0]);
  const base = path.dirname(manifest);
  const text = decode(await readRegular(manifest, MAX_PLAN, 'Plan'));
  const plan = lineage ? parsePlan(text) : JSON.parse(text);
  if (lineage) validateLineage(plan);
  else validatePlan(plan);
  if (external) {
    if (lineage) {
      const {lineageExternal} = await import('./lineage-external.mjs');
      return lineageExternal(plan, base, options);
    }
    const {traceExternal} = await import('./trace-external.mjs');
    return traceExternal(plan, base, options);
  }
  const tooLarge = 'CSV ' + (lineage ? 'lineage' : 'trace') + ' exceeds the 64 MiB aggregate CSV limit';
  const session = open_csv_trace();
  let loadedBytes = 0;
  const budget = {fields:4194304, scans:1000000};
  for (const table of plan.tables) {
    const refs = plan.relationships.filter(r => r.child === table.name);
    const visits = 1 + refs.length;
    const columns = new Set(table.keys);
    if (lineage) {
      for (const ref of refs) for (const key of ref.references) columns.add(key);
      for (const m of plan.mappings) {
        const r = plan.relationships[m.relationship_index];
        if (r.parent === table.name) columns.add(m.source);
        if (r.child === table.name) columns.add(m.target);
      }
    }
    for (const relative of [table.before, table.after]) {
      const file = await realpath(path.resolve(base, relative));
      const resolved = path.relative(base, file);
      if (resolved === '..' || resolved.startsWith('..' + path.sep) || path.isAbsolute(resolved)) {
        throw Error('CSV escapes plan directory: ' + relative);
      }
      const info = await stat(file);
      if (info.size > MAX_TOTAL_CSV - loadedBytes) {
        throw Error(tooLarge);
      }
      const bytes = await readRegular(file, MAX_FILE, relative);
      loadedBytes += bytes.length;
      if (loadedBytes > MAX_TOTAL_CSV) throw Error(tooLarge);
      if (lineage) chargeLineageInput(bytes,budget,visits,columns.size);
      add_trace_csv(session, lineage
        ? open_projected_lookup_csv(relative, decode(bytes), [...columns])
        : open_lookup_csv(relative, decode(bytes, true)));
    }
  }
  const compare = lineage ? lineage_csv_json : trace_csv_json;
  const report = JSON.parse(compare(session, JSON.stringify(plan)));
  if (!report.complete) throw Error(report.message);
  return {report, exitCode: report.ok ? 0 : 1};
}
