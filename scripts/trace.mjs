// The host validates the trace plan and opens local files; graph and attribution
// are implemented in the MoonBit core.
import {readFile, realpath, stat} from 'node:fs/promises';
import path from 'node:path';
import {
  open_lookup_csv, safe_resource_path, open_csv_trace, add_trace_csv, trace_csv_json,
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

export async function traceCsv(args) {
  const external = args.includes('--external');
  let options;
  if (external) {
    const {diskOptions} = await import('./disk-csv.mjs');
    options = diskOptions(args);
    args = options.args;
  }
  if (args.length !== 1 || !args[0] || args[0].startsWith('--')) {
    throw Error('Usage: csv trace PLAN.json');
  }
  const manifest = await realpath(args[0]);
  const base = path.dirname(manifest);
  const plan = JSON.parse(decode(await readRegular(manifest, MAX_PLAN, 'Plan')));
  validatePlan(plan);
  if (external) {
    const {traceExternal} = await import('./trace-external.mjs');
    return traceExternal(plan, base, options);
  }
  const session = open_csv_trace();
  let loadedBytes = 0;
  for (const table of plan.tables) {
    for (const relative of [table.before, table.after]) {
      const file = await realpath(path.resolve(base, relative));
      const resolved = path.relative(base, file);
      if (resolved === '..' || resolved.startsWith('..' + path.sep) || path.isAbsolute(resolved)) {
        throw Error('CSV escapes plan directory: ' + relative);
      }
      const info = await stat(file);
      if (info.size > MAX_TOTAL_CSV - loadedBytes) {
        throw Error('CSV trace exceeds the 64 MiB aggregate CSV limit');
      }
      const bytes = await readRegular(file, MAX_FILE, relative);
      loadedBytes += bytes.length;
      if (loadedBytes > MAX_TOTAL_CSV) throw Error('CSV trace exceeds the 64 MiB aggregate CSV limit');
      add_trace_csv(session, open_lookup_csv(relative, decode(bytes, true)));
    }
  }
  const report = JSON.parse(trace_csv_json(session, JSON.stringify(plan)));
  if (!report.complete) throw Error(report.message);
  return {report, exitCode: report.ok ? 0 : 1};
}
