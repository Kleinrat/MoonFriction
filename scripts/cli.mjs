#!/usr/bin/env node
import {readFile,realpath,stat,lstat,link,mkdtemp,mkdir,open,writeFile,rename,rm} from 'node:fs/promises';
import {createReadStream,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {createHash} from 'node:crypto';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {isDeepStrictEqual} from 'node:util';
const isCli = process.argv[1] && (await realpath(process.argv[1]).catch(() => null)) === fileURLToPath(import.meta.url);
const apiUrl = new URL('../_build/js/release/build/src/api/api.js', import.meta.url);
const {portable_pattern_json,portable_date_plan_json,open_csv_recovery,bind_hidden_files_json,safe_resource_path:safeRelative,local_v1_resource_path:localV1,open_group_count_csv,compare_group_count_streams,compare_versions_json,reference_impact_json,diagnose_versions_json,open_lookup_csv,open_reconcile_master,open_reconcile_detail,open_reconcile_export,relationship_plan_json,schema_diff_json,is_descriptor_json,inspect_json,inspect_data_package_json,validate_data_package_profiles_json,
  inspect_package_with_patterns_json,validate_profiles_with_patterns_json,validate_tables_with_patterns_json,
  validate_mixed_json,validate_json_files,open_schema_impact_csv,open_csv_stream_with_patterns,open_csv_normalizer,push_csv_chunk,finish_csv_stream} = await import(apiUrl).catch(error => {
  if (!isCli || error.code !== 'ERR_MODULE_NOT_FOUND' || error.url !== apiUrl.href) throw error;
  console.error(JSON.stringify({ok:false, error:
    'MoonFriction CLI is not built. Run sh scripts/build.sh at the project root or extract the prebuilt transit-replay ZIP.'}));
  process.exit(2);
});
const packageFileLimit = 16 * 1024 * 1024;
function decode(bytes, file) {
  try {
    return new TextDecoder('utf-8', {fatal: true}).decode(bytes);
  } catch (error) {
    if (file && !isRemote(file)) error.message += ' in ' + file;
    throw error;
  }
}
// A BOM selects the order for UTF-16, but cannot override an explicit LE/BE.
// Resolve only the first two bytes of each part, even across short reads.
function tableDecoder(encoding = 'utf-8', file, ignoreBOM = false) {
  const options = {fatal: true, ignoreBOM};
  let decoder = new TextDecoder(encoding, options);
  if (!decoder.encoding.startsWith('utf-16')) return decoder;
  const auto = encoding.trim().toLowerCase() === 'utf-16';
  let first = true, prefix;
  return {decode(bytes, mode) {
    if (first) {
      if (prefix) bytes = bytes ? Buffer.concat([prefix, bytes]) : prefix;
      if (mode?.stream && bytes.length < 2) {
        prefix = bytes;
        return '';
      }
      first = false;
      const signature = bytes?.[0] === 0xfe && bytes[1] === 0xff ? 'utf-16be'
        : bytes?.[0] === 0xff && bytes[1] === 0xfe ? 'utf-16le' : null;
      if (signature && signature !== decoder.encoding) {
        if (!auto) throw Error('Byte order mark contradicts ' + encoding + ' in ' + file);
        decoder = new TextDecoder(signature, options);
      }
    }
    try {
      return decoder.decode(bytes, mode);
    } catch (error) {
      // Keep the decoder's error type and code for programmatic callers.
      if (file && !isRemote(file)) error.message += ' in ' + file;
      throw error;
    }
  }};
}
// Batch table parsers consume one leading signature themselves.
const decodeTable = (bytes, encoding, file) => tableDecoder(encoding, file, true).decode(bytes);
const isRemote = value => /^https?:\/\//i.test(value);
const isPackageDescriptor = relative => path.posix.normalize(relative) === 'datapackage.json';
// The core accepts POSIX filenames. Win32 cannot store some of them; report a
// host limitation instead of a misleading missing-file or descriptor error.
function windowsPathProblem(relative) {
  if (process.platform !== 'win32') return null;
  for (const part of relative.split('/')) {
    if (!part || part === '.' || part === '..') continue;
    if (/[<>:"|?*\u0000-\u001f]/.test(part)) return 'character not allowed in Windows filenames';
    if (/[. ]$/.test(part)) return 'trailing dot or space is not allowed in Windows filenames';
    if (/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i.test(part)) return 'reserved Windows device name';
  }
  return null;
}

async function containedFile(base, relative) {
  if (!localV1(relative)) throw Error('Invalid local resource path: ' + relative);
  const problem = windowsPathProblem(relative);
  if (problem) {
    throw Error('POSIX path is valid but cannot be stored on this Windows host (' + problem + '): ' + relative);
  }
  const file = await realpath(path.resolve(base, relative));
  const rel = path.relative(base, file);
  if (rel === '..' || rel.startsWith('..' + path.sep) || path.isAbsolute(rel)) {
    throw Error('Resource escapes package directory: ' + relative);
  }
  // Check the resolved target as well, including links into repository
  // metadata. The leading ./ keeps a legal POSIX colon out of the URI prefix.
  if (!localV1('./' + rel.split(path.sep).join('/'))) {
    throw Error('Invalid resolved package path: ' + relative);
  }
  const info = await stat(file);
  if (!info.isFile()) throw Error('Expected a regular file: ' + relative);
  return {file, size: info.size};
}

async function readPackageFile(base, relative) {
  const {file, size} = await containedFile(base, relative);
  if (size > packageFileLimit) {
    throw Error('Resource must be a regular file of at most 16 MiB: ' + relative);
  }
  return readFile(file);
}

// A reviver only sees the last occurrence of a key. Check the original text
// with the same parser as the core before expanding any references.
function parseDocument(text, resource = '', field = '', file = '') {
  if (!is_descriptor_json(text)) {
    if (!field) return {report: JSON.parse(inspect_json(text))};
    // A malformed profile registry is a command configuration error. A
    // syntactically valid registry with ambiguous keys is a descriptor error.
    if (field === 'profile' && file === '--profile-schemas') JSON.parse(text);
    return resourceError(resource, field, 'Invalid JSON or duplicate member in ' + file);
  }
  try {
    // Preserve number literals, including extension metadata.
    const document = JSON.parse(text, (_key, value, context) =>
      typeof value === 'number' ? JSON.rawJSON(context.source) : value);
    return {document};
  } catch (error) {
    // V8 walks the reviver recursively even when the JSON parser is stack safe.
    if (!(error instanceof RangeError)) throw error;
    return resourceError(resource, field, 'JSON nesting exceeds the host limit in ' + (file || 'descriptor'));
  }
}

function parseReference(bytes, resource, field, locator) {
  const result = parseDocument(decode(bytes, locator), resource, field, locator);
  if (result.report) return result;
  const value = result.document;
  if (!value || typeof value !== 'object' || Array.isArray(value) || JSON.isRawJSON(value)) {
    return resourceError(resource, field, 'Expected a JSON object in ' + locator);
  }
  return result;
}

const patternExportHint = 'XSD rules. Python readers can silently reinterpret class subtraction, reject XML classes or accept a final LF. Use --python-patterns for Frictionless 5 or --portable-patterns for a shared body.';

// Descriptor preflight does not require a CSV. Export separately checks rows.
function inspectPatterns(descriptor, report) {
  const checks = [];
  for (const item of descriptor.resources) {
    for (const field of item.schema?.fields ?? []) {
      const rule = field.constraints?.pattern;
      if (typeof rule !== 'string') continue;
      const result = JSON.parse(portable_pattern_json(rule, 'python'));
      checks.push({resource: item.name, field: field.name,
        pythonExport: result.error ? 'unsupported' : 'convertible',
        ...(rule.includes('-[') ? {review: 'Possible XSD class subtraction. Python may close the class at the first ] or reject the rule. Compare real values before sharing.'} : {}),
        ...(result.error ? {reason: result.error} : {})});
    }
  }
  if (checks.length) Object.assign(report, {patternExportHint, patternChecks: checks});
}

async function loadDescriptor(descriptorPath, inspectExports = false) {
  const full = await realpath(descriptorPath);
  const base = path.dirname(full);
  let text = decode(await readFile(full), descriptorPath);
  const parsed = parseDocument(text);
  if (parsed.report) return parsed;
  const descriptor = parsed.document;
  const references = new Map();
  for (const item of Array.isArray(descriptor?.resources) ? descriptor.resources : []) {
    for (const field of ['schema', 'dialect']) {
      const ref = item?.[field];
      if (typeof ref !== 'string') continue;
      const resource = typeof item.name === 'string' ? item.name : '';
      if (!localV1(ref)) {
        return resourceError(resource, field, 'Expected a local relative ' + field + ' path inside the package');
      }
      if (!references.has(ref)) {
        const result = parseReference(await readPackageFile(base, ref), resource, field, ref);
        if (result.report) return result;
        references.set(ref, result.document);
      }
      item[field] = references.get(ref);
    }
  }
  if (references.size) text = JSON.stringify(descriptor);
  const report = JSON.parse(inspect_json(text));
  if (inspectExports && report.ok) inspectPatterns(descriptor, report);
  return {base, text, report};
}

function resourceError(resource, field, message) {
  return {report: {ok: false, errors: [{code: 'descriptor', resource, row: 0, field, message}]}};
}

async function readRemoteResource(location) {
  const address = new URL(location);
  if (!['http:', 'https:'].includes(address.protocol) || address.username || address.password) {
    throw Error('Expected an HTTP(S) resource URL without credentials');
  }
  const response = await fetch(address, {
    redirect: 'error', credentials: 'omit', signal: AbortSignal.timeout(15000),
  });
  if (!response.ok || response.body === null) {
    await response.body?.cancel();
    throw Error('Remote resource returned HTTP ' + response.status);
  }
  if (Number(response.headers.get('content-length')) > packageFileLimit) {
    await response.body.cancel();
    throw Error('Remote resource exceeds 16 MiB');
  }
  const chunks = [];
  let total = 0;
  for await (const chunk of response.body) {
    total += chunk.length;
    if (total > packageFileLimit) throw Error('Remote resource exceeds 16 MiB');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks, total);
}

async function readRelativePackageFile(base, relative) {
  if (typeof base === 'string') return readPackageFile(base, relative);
  if (!safeRelative(relative)) throw Error('Invalid remote resource path: ' + relative);
  const encoded = relative.split('/').map(encodeURIComponent).join('/');
  return readRemoteResource(new URL(encoded, base).href);
}

function checkPatternMode(value) {
  if (value !== 'xsd' && value !== 'python') throw Error('Expected --pattern-mode xsd or python');
  return value;
}

function validationPolicy(compat, reference, mode) {
  const fields = reference ? 'reference' : compat ? 'frictionless' : 'strict';
  return {fields, patterns: mode === undefined ? '' : checkPatternMode(mode)};
}

// Walk only v1 field rules. JSON.rawJSON keeps numeric extension metadata
// verbatim. Alias edits are opt-in, before preflight, including external schemas.
function rewritePatterns(resources, target, changes) {
  let bytes = 0;
  for (const item of Array.isArray(resources) ? resources : []) {
    if (!Array.isArray(item?.schema?.fields)) continue;
    for (const field of item.schema.fields) {
      const rule = field?.constraints?.pattern;
      if (typeof rule !== 'string') continue;
      const resource = typeof item.name === 'string' ? item.name : '';
      const name = typeof field.name === 'string' ? field.name : '';
      const result = JSON.parse(portable_pattern_json(rule, target));
      if (result.error) return resourceError(resource, name, result.error);
      bytes += Buffer.byteLength(JSON.stringify(result.pattern));
      if (bytes > packageFileLimit) return resourceError(resource, name, 'Converted patterns exceed 16 MiB');
      if (rule !== result.pattern) {
        changes.push({resource, field: name});
        field.constraints.pattern = result.pattern;
      }
    }
  }
}

async function prepareBundle(descriptorPath, {allowRemote = false, profileSchemas, hidden, compatFrictionless = false, referenceFrictionless = false, patternMode, aliases, preservePartial} = {}) {
  const policy = preservePartial ? {fields: 'preserve-partial', patterns: 'xsd'}
    : validationPolicy(compatFrictionless, referenceFrictionless, patternMode);
  const {base, descriptorText, descriptorBytes, report: manifest, profileDocuments, bindings} =
    await loadDataPackage(descriptorPath, false, {allowRemote, profileSchemas, hidden, policy, aliases});
  if (!manifest.ok) return {report: manifest};
  // Frictionless writes Python codec labels. Normalize only the read plan,
  // leaving the original descriptor and bytes intact for package export.
  for (const item of manifest.resources) {
    switch (item.encoding?.toLowerCase()) {
      case 'utf-8-sig': item.encoding = 'utf-8'; break;
      case 'utf-16-le': item.encoding = 'utf-16le'; break;
      case 'utf-16-be': item.encoding = 'utf-16be'; break;
    }
  }
  const parsed = parseDocument(descriptorText);
  if (parsed.report) return parsed;
  const descriptor = parsed.document;
  const locations = new Map(manifest.resources.map(item => [item.name, item]));
  const cache = new Map();
  const files = new Map();
  async function read(location) {
    if (!cache.has(location)) {
      const bytes = isRemote(location)
        ? await readRemoteResource(location)
        : await readRelativePackageFile(base, bindings?.get(location) ?? location);
      cache.set(location, bytes);
    }
    return cache.get(location);
  }
  const references = Object.create(null);
  let hasReferences = false;
  for (const item of descriptor.resources) {
    const info = locations.get(item.name);
    for (const [field, ref] of [['schema', info.schemaReference], ['dialect', info.dialectReference]]) {
      if (ref === undefined) continue;
      if (!(isRemote(ref) ? allowRemote : localV1(ref))) {
        return resourceError(item.name, field, 'Expected a contained relative path or an enabled remote reference');
      }
      const bytes = await read(ref);
      const result = parseReference(bytes, item.name, field, bindings?.get(ref) ?? ref);
      if (result.report) return result;
      const {document} = result;
      if (aliases && field === 'schema') {
        const failure = rewritePatterns([{name: item.name, schema: document}], 'canonical', aliases);
        if (failure) return failure;
      }
      if (profileDocuments || preservePartial) {
        // Keep the original locators and copy the exact schema/dialect bytes.
        // The expanded object is used only for export hints in this mode.
        if (preservePartial) item[field] = document;
        references[ref] = document;
        if (!isRemote(ref)) {
          files.set(ref, {path: ref, bytes});
        }
      } else {
        item[field] = document;
        hasReferences = true;
      }
    }
  }
  const text = hasReferences ? JSON.stringify(descriptor) : descriptorText;
  const resolved = (profileDocuments || preservePartial) && JSON.stringify(references);
  // Preflight and validation must compile the same field rules and patterns.
  const validate = inputs => validate_tables_with_patterns_json(text, profileDocuments || '{}', resolved || '{}',
    inputs, policy.fields, policy.patterns);
  // Compare field coercion with the same pattern dialect, including reference defaults.
  const strictCheck = inputs => validate_tables_with_patterns_json(text, profileDocuments || '{}', resolved || '{}',
    inputs, 'strict', policy.patterns || (referenceFrictionless ? 'python' : 'xsd'));
  const preflight = JSON.parse(validate(''));
  if (!preflight.ok) return {report: preflight};
  const relationships = (inputs, counts = '') => relationship_plan_json(text, profileDocuments || '{}', resolved || '{}', inputs, counts);
  return {base, descriptor, descriptorBytes, manifest, text, files, read, validate, strictCheck, relationships, tableDecoder, bindings};
}

// Date semantics and CSV conversion live in MoonBit. Only the host can
// replace encoded bytes and update the corresponding integrity metadata.
function portableBundle(prepared, inputs, data, report) {
  const {text, manifest, files, descriptor} = prepared;
  if (manifest.profiles) throw Error('Portable dates require resolved built-in profiles');
  const plan = JSON.parse(portable_date_plan_json(text, data));
  if (plan.error) throw Error(plan.error);
  const seen = new Set();
  for (const resource of manifest.resources) {
    for (const name of resource.paths ?? []) {
      const key = path.posix.normalize(name).normalize('NFC').toLowerCase();
      if (seen.has(key)) throw Error('Portable dates require distinct local resource paths');
      seen.add(key);
    }
  }
  const changes = [];
  for (const {index, fields, parts, missingValues} of plan.changes) {
    const item = descriptor.resources[index];
    for (const {column, format, ...bounds} of fields) {
      const field = item.schema.fields[column];
      changes.push({resource: item.name, field: field.name, from: field.format, to: format});
      field.format = format;
      if (Object.keys(bounds).length) Object.assign(field.constraints, bounds);
    }
    if (!parts) continue;
    const resource = manifest.resources[index];
    if (resource.location !== 'local' || parts.length !== resource.paths.length ||
        (item.format ? item.format.toLowerCase() !== 'csv' :
          item.mediatype === 'application/json' || resource.paths.every(p => p.toLowerCase().endsWith('.json')))) {
      throw Error('Week conversion requires local CSV files');
    }
    const buffers = parts.map((part, i) => {
      const bytes = Buffer.from(part, 'utf8');
      if (bytes.length > packageFileLimit) throw Error('Converted part exceeds 16 MiB');
      files.get(resource.paths[i]).bytes = bytes;
      return bytes;
    });
    inputs[index].parts = parts;
    item.encoding = 'utf-8';
    item.schema.missingValues = [...new Set(missingValues)];
    delete item.dialect; // Re-encoded with a header, comma and doubled quotes.
    if (item.bytes !== undefined) item.bytes = buffers.reduce((sum,b) => sum + b.length, 0);
    if (item.hash !== undefined) {
      const prefix = item.hash.slice(0, item.hash.indexOf(':') + 1);
      const digest = createHash(prefix.slice(0, -1) || 'md5');
      for (const bytes of buffers) digest.update(bytes);
      item.hash = prefix + digest.digest('hex');
    }
    verifyResource(item, buffers);
  }
  const descriptorText = JSON.stringify(descriptor);
  const strict = JSON.parse(validate_mixed_json(descriptorText, JSON.stringify(inputs)));
  if (!strict.ok) return {report: strict};
  return {report: {...report, portableDates: changes}};
}

// Import accepts Frictionless 5 field values by default. Ordinary export and
// analysis remain strict. Portable export revalidates the output strictly.
export async function loadBundle(descriptorPath, {
  allowRemote = false, profileSchemas, analyze = false, exporting = false, portableDates = false, hidden,
  portablePatterns = false, pythonPatterns = false, normalizePatternBlocks = false, preservePartial = false,
  strict = false, referenceFrictionless = false, patternMode, compatFrictionless = !strict && !analyze && !exporting, validationOnly = false,
} = {}) {
  const target = pythonPatterns ? 'python' : portablePatterns ? 'portable' : null;
  if (preservePartial !== false && (preservePartial !== true || !exporting || target || portableDates ||
      allowRemote || profileSchemas || analyze || validationOnly || strict || hidden || referenceFrictionless || compatFrictionless)) {
    throw Error('Use --preserve-partial only for local export without conversions or custom profiles');
  }
  if (normalizePatternBlocks && !target) throw Error('Choose a pattern export target before normalizing blocks');
  if (target && (!exporting || (portablePatterns && pythonPatterns) || allowRemote || profileSchemas ||
                 analyze || validationOnly || strict || hidden || referenceFrictionless)) {
    throw Error('Choose one pattern target for local export without custom profiles');
  }
  const aliases = normalizePatternBlocks ? [] : undefined;
  if (portableDates && (!exporting || strict || validationOnly || analyze || allowRemote || profileSchemas || hidden || referenceFrictionless)) {
    throw Error('Use --portable-dates only for local export without custom profiles');
  }
  if ((strict && compatFrictionless) || (referenceFrictionless && !compatFrictionless)) {
    throw Error('Conflicting field policies');
  }
  if (patternMode !== undefined && (analyze || exporting)) throw Error('Pattern mode is for validation only');
  if (compatFrictionless && (analyze || exporting)) throw Error('Compatibility mode is for validation only');
  if (hidden && (analyze || exporting)) throw Error('Hidden file grants are for local validation only');
  const prepared = await prepareBundle(descriptorPath, {allowRemote, profileSchemas, hidden, compatFrictionless: compatFrictionless || portableDates, referenceFrictionless, patternMode, aliases, preservePartial});
  if (prepared.report) return prepared;
  const {manifest, text, files, read, validate, strictCheck, relationships, bindings} = prepared;
  const inputs = [];
  for (const resource of manifest.resources) {
    if (resource.location === 'remote' && !allowRemote) {
      return resourceError(resource.name, 'path', 'Remote resources require --allow-remote');
    }
    const parts = [];
    for (const name of resource.paths ?? []) {
      if (exporting && resource.location === 'local' && isPackageDescriptor(name)) {
        throw Error('A resource cannot overwrite the exported datapackage.json');
      }
      const bytes = await read(name);
      if (resource.location === 'local') files.set(name, {path: name, bytes});
      parts.push(bytes);
    }
    if (resource.location !== 'inline') verifyResource(resource, parts);
    const decoded = parts.map((bytes, i) => {
      const file = resource.paths[i];
      return decodeTable(bytes, resource.encoding, bindings?.get(file) ?? file);
    });
    inputs.push({name: resource.name, parts: decoded});
  }
  const data = JSON.stringify(inputs);
  const report = JSON.parse(analyze ? relationships(data) : validate(data));
  if (bindings) {
    for (const diagnostics of [report.errors, report.warnings]) {
      for (const issue of diagnostics ?? []) {
        for (const span of [issue.source, issue.firstOccurrence]) {
          if (span && bindings.has(span.path)) span.path = bindings.get(span.path);
        }
      }
    }
  }
  // An exported Table Schema cannot carry the caller's Python dialect.
  const pythonValidation = patternMode === 'python' || (patternMode === undefined && referenceFrictionless);
  if (hidden || validationOnly || pythonValidation) return {report, validationOnly: true};
  if (portableDates) {
    if (!report.ok) return {report};
    const converted = portableBundle(prepared, inputs, data, report);
    if (!converted.report.ok) return converted;
    Object.assign(report, converted.report);
  }
  if (exporting && report.ok) {
    for (const item of prepared.descriptor.resources) {
      for (const field of item.schema?.fields ?? []) {
        if (!target && typeof field.constraints?.pattern === 'string') {
          report.patternExportHint = patternExportHint;
        }
        if (['date', 'datetime'].includes(field.type) && field.format?.split('%%').some(part => part.includes('%e'))) {
          report.dateExportHint = 'Preserved C %e. For Python readers export with --portable-dates.';
        }
      }
    }
  }
  if (preservePartial && report.ok) {
    report.exportPolicy = 'preserve-partial';
    return {descriptor: JSON.parse(text), descriptorText: text, descriptorBytes: prepared.descriptorBytes,
      files: [...files.values()], report, preservePartial: true};
  }
  if (exporting && report.ok && (portableDates || target)) {
    if (manifest.profiles) throw Error('Converted export requires built-in profiles');
    if (target) {
      const changes = [];
      const failure = rewritePatterns(prepared.descriptor.resources, target, changes);
      if (failure) return failure;
      report.patternExport = {target, changes, normalizedBlocks: aliases ?? []};
      report.patternExportHint = pythonPatterns
        ? 'Python-only absolute end. Validate with --pattern-mode python. This copy is not XSD.'
        : 'Whole-value XSD rules. Frictionless 5 can accept a final LF. Use --python-patterns for that reader.';
    }
    // Check the exact emitted rules against the final (possibly date-normalized)
    // rows before staging. Never fall back to exporting an unsupported rule.
    const descriptorText = JSON.stringify(prepared.descriptor);
    if (Buffer.byteLength(descriptorText) + 1 > packageFileLimit) throw Error('Converted descriptor exceeds 16 MiB');
    if (target) {
      const rows = portableDates ? JSON.stringify(inputs) : data;
      for (const mode of pythonPatterns ? ['python'] : ['xsd', 'python']) {
        const check = JSON.parse(validate_tables_with_patterns_json(descriptorText, '{}', '{}', rows, 'strict', mode));
        if (!check.ok) return {report: check};
      }
    }
    return {descriptor: JSON.parse(descriptorText), descriptorText, files: [...files.values()], report};
  }
  // A JS caller can pass the returned bundle directly to exportBundle. Check
  // the same bytes and resolved profiles before making it exportable. A schema
  // bound or enum may need compatibility even if there are no rows to warn on.
  if (compatFrictionless && report.ok && (report.warning_count || !JSON.parse(strictCheck(data)).ok)) {
    return {report, validationOnly: true};
  }
  return {descriptor: JSON.parse(text), descriptorText: text, files: [...files.values()], report};
}
export async function exportBundle(bundle,destination){
  if (bundle.validationOnly) throw Error('Cannot export a validation-only bundle. Use strict validation without hidden file grants.');
  if(!bundle.report.ok) throw Error('Refusing to export an invalid package');
  if (bundle.files.some(f => !localV1(f.path))) throw Error('Invalid local export path');
  if (bundle.files.some(f => isPackageDescriptor(f.path))) throw Error('A resource cannot overwrite the exported datapackage.json');
  const dest=path.resolve(destination),parent=path.dirname(dest);
  await mkdir(parent,{recursive:true});
  // Publish a staged directory; never merge into or overwrite an existing destination.
  try {await stat(dest);throw Error('Destination already exists');}catch(e){if(e.code!=='ENOENT')throw e;}
  const stage=await mkdtemp(path.join(parent,'.moonfriction-'));
  try{
    for(const f of bundle.files){const target=path.join(stage,f.path);await mkdir(path.dirname(target),{recursive:true});await writeFile(target,f.bytes);}
    const manifest = path.join(stage, 'datapackage.json');
    if (bundle.preservePartial) {
      await writeFile(manifest, bundle.descriptorBytes, {flag: 'wx'});
      // Reopen through the same narrow policy before publishing. This catches
      // missing references, path collisions and invalid changes by JS callers.
      const copy = await loadBundle(manifest, {exporting: true, preservePartial: true});
      if (!copy.report.ok || !isDeepStrictEqual(copy.report, bundle.report) ||
          !copy.descriptorBytes.equals(bundle.descriptorBytes) || !isDeepStrictEqual(copy.files, bundle.files)) {
        throw Error('Staged partial export did not match the validated package');
      }
    } else {
      await writeFile(manifest, (bundle.descriptorText ?? JSON.stringify(bundle.descriptor,null,2))+'\n',{flag:'wx'});
    }
    // Recheck for ordinary accidental overwrite before rename.
    try {await stat(dest);throw Error('Destination already exists');}catch(e){if(e.code!=='ENOENT')throw e;}
    await rename(stage,dest);
  }catch(e){await rm(stage,{recursive:true,force:true});throw e;}
}
function verifyResource(resource, parts) {
  if (resource.bytes !== undefined &&
      parts.reduce((total, bytes) => total + bytes.length, 0) !== resource.bytes) {
    throw Error('Resource size does not match bytes: ' + resource.name);
  }
  if (resource.hash !== undefined) {
    const separator = resource.hash.indexOf(':');
    const algorithm = separator === -1 ? 'md5' : resource.hash.slice(0, separator);
    const expected = resource.hash.slice(separator + 1).toLowerCase();
    const digest = createHash(algorithm);
    for (const bytes of parts) digest.update(bytes);
    if (digest.digest('hex') !== expected) {
      throw Error('Resource checksum does not match hash: ' + resource.name);
    }
  }
}
async function loadDataPackage(descriptorPath, readLocalFiles, {allowRemote = false, profileSchemas, hidden, aliases, policy = validationPolicy(false, false)} = {}) {
  if (hidden && (readLocalFiles || allowRemote || profileSchemas || isRemote(descriptorPath))) {
    throw Error('Hidden file grants require a local descriptor without remote or profile options');
  }
  let base;
  let descriptorBytes;
  if (isRemote(descriptorPath)) {
    if (!allowRemote) throw Error('Remote descriptors require --allow-remote');
    descriptorBytes = await readRemoteResource(descriptorPath);
    base = new URL('.', descriptorPath);
  } else {
    const full = await realpath(descriptorPath);
    base = path.dirname(full);
    descriptorBytes = await readFile(full);
  }
  let descriptorText = decode(descriptorBytes, descriptorPath);
  if (aliases) {
    const parsed = parseDocument(descriptorText);
    if (parsed.report) return parsed;
    const failure = rewritePatterns(parsed.document?.resources, 'canonical', aliases);
    if (failure) return failure;
    if (aliases.length) descriptorText = JSON.stringify(parsed.document);
  }
  let bindings;
  if (hidden) {
    const plan = JSON.parse(bind_hidden_files_json(descriptorText, JSON.stringify(hidden)));
    if (plan.error) {
      if (!is_descriptor_json(descriptorText)) return {report: JSON.parse(inspect_data_package_json(descriptorText))};
      throw Error(plan.error);
    }
    descriptorText = plan.descriptor;
    bindings = new Map(Object.entries(plan.files));
  }
  const inspect = text => inspect_package_with_patterns_json(text, policy.fields, policy.patterns);
  let report = JSON.parse(inspect(descriptorText));
  let profileDocuments;
  if (report.ok && (report.profiles || profileSchemas)) {
    const documents = Object.create(null);
    if (profileSchemas) {
      const result = parseDocument(decode(await readFile(profileSchemas), profileSchemas), '', 'profile', '--profile-schemas');
      if (result.report) return result;
      const supplied = result.document;
      if (!supplied || typeof supplied !== 'object' || Array.isArray(supplied) || JSON.isRawJSON(supplied)) {
        throw Error('Expected a JSON object in --profile-schemas');
      }
      Object.assign(documents, supplied);
    }
    for (const id of report.profiles ?? []) {
      if (!Object.hasOwn(documents, id) && allowRemote && isRemote(id)) {
        const result = parseDocument(decode(await readRemoteResource(id)), '', 'profile', id);
        if (result.report) return result;
        documents[id] = result.document;
      }
    }
    if (report.profiles) {
      profileDocuments = JSON.stringify(documents);
      const validation = JSON.parse(validate_profiles_with_patterns_json(descriptorText, profileDocuments, policy.fields, policy.patterns));
      if (!validation.ok) report = validation;
    }
  }
  const files = new Map();
  if (report.ok && readLocalFiles) {
    const references = new Map();
    for (const resource of report.resources) {
      if (resource.location === 'local') {
        for (const file of resource.paths) files.set(file, null);
      }
      for (const [field, ref] of [['schema', resource.schemaReference], ['dialect', resource.dialectReference]]) {
        if (ref && !isRemote(ref)) {
          if (!localV1(ref)) throw Error('Invalid descriptor reference: ' + ref);
          files.set(ref, null);
          if (!references.has(ref)) references.set(ref, {name: resource.name, field});
        }
      }
    }
    if ([...files.keys()].some(isPackageDescriptor)) {
      throw Error('A resource cannot overwrite the exported datapackage.json');
    }
    for (const file of files.keys()) {
      const bytes = await readRelativePackageFile(base, file);
      if (references.has(file)) {
        const {name, field} = references.get(file);
        const result = parseReference(bytes, name, field, file);
        if (result.report) return result;
        references.set(file, result.document);
      }
      files.set(file, {path: file, bytes});
    }
    if (references.size) {
      // Apply the same MoonBit checks as for inline Table Schemas. Keep the
      // original locators in the exported descriptor and the CLI report.
      const parsed = parseDocument(descriptorText);
      if (parsed.report) return parsed;
      const expanded = parsed.document;
      let changed = false;
      for (const item of expanded.resources) {
        if (item.profile === 'tabular-data-resource' && references.has(item.schema)) {
          item.schema = references.get(item.schema);
          changed = true;
        }
      }
      if (changed) {
        const checked = JSON.parse(inspect(JSON.stringify(expanded)));
        if (!checked.ok) return {report: checked};
      }
    }
    for (const resource of report.resources) {
      if (resource.location === 'local') verifyResource(resource, resource.paths.map(file => files.get(file).bytes));
    }
  }
  return {base, descriptorText, report, profileDocuments, bindings, files: [...files.values()],
    descriptorBytes: policy.fields === 'preserve-partial' ? descriptorBytes : undefined};
}
export async function checkJsonFiles(descriptorPath, mappings) {
  const {text: descriptor, report} = await loadDescriptor(descriptorPath);
  if (!report.ok) return report;
  const batches = [];
  for (const mapping of mappings) {
    const separator = mapping.indexOf('=');
    if (separator < 1 || separator === mapping.length - 1) {
      throw Error('Expected RESOURCE=FILE.json');
    }
    const name = mapping.slice(0, separator);
    const file = mapping.slice(separator + 1);
    const info = await stat(file);
    if (!info.isFile() || info.size > packageFileLimit) {
      throw Error('Resource must be a regular file of at most 16 MiB: ' + file);
    }
    // Pass the original text so JavaScript never rounds Int64 identifiers.
    batches.push({name, text: decode(await readFile(file))});
  }
  return JSON.parse(validate_json_files(descriptor, JSON.stringify(batches)));
}
// Node owns file handles and UTF-8 decoder state; MoonBit owns CSV and validation.
export async function validateStream(schemaPath, csvPath, args = [], highWaterMark = 65536) {
  const {dialect, limit, patternMode} = await streamOptions(args, '--max-errors');
  const session = open_csv_stream_with_patterns(decode(await readFile(schemaPath)), path.basename(csvPath), dialect, limit, patternMode);
  return readCsvSession(session, csvPath, highWaterMark);
}

async function normalizeCsv(input, output, options) {
  const recovering = options.length === 1 && options[0] === '--recover-quotes';
  if (recovering) options = [];
  if (!input || !output || input.startsWith('--') || output.startsWith('--') ||
      (options.length && (options.length !== 2 || options[0] !== '--dialect' ||
        !options[1] || options[1].startsWith('--')))) {
    throw Error('Usage: csv normalize INPUT.csv OUTPUT.csv [--dialect FILE | --recover-quotes]');
  }
  const dialect = options.length ? decode(await readFile(options[1])) : '{}';
  const existing = await lstat(output).catch(error => {
    if (error.code !== 'ENOENT') throw error;
    return null;
  });
  if (existing) throw Error('Output already exists: ' + output);
  const stage = await mkdtemp(path.join(path.dirname(output), '.moonfriction-normalize-'));
  const staged = path.join(stage, 'output.csv');
  try {
    const handle = await open(staged, 'wx');
    let report;
    try {
      let buffer = '';
      const emit = record => {
        buffer += record;
        if (buffer.length >= 65536) {
          writeFileSync(handle.fd, buffer);
          buffer = '';
        }
      };
      const name = path.basename(input);
      const session = recovering ? open_csv_recovery(name, emit) : open_csv_normalizer(name, dialect, emit);
      report = await readCsvSession(session, input, 65536);
      if (!report.ok) return report;
      if (buffer) writeFileSync(handle.fd, buffer);
    } finally {
      await handle.close();
    }
    // link creates the new name atomically and fails if another writer won the race.
    await link(staged, output);
    return report;
  } finally {
    await rm(stage, {recursive: true, force: true});
  }
}

async function streamOptions(args, limitFlag) {
  const options = new Map();
  const flags = [limitFlag, '--delimiter', '--quote', '--dialect'];
  if (limitFlag === '--max-errors') flags.push('--pattern-mode');
  for (let i = 0; i < args.length; i += 2) {
    const flag = args[i];
    if (!flags.includes(flag) ||
        i + 1 >= args.length || options.has(flag)) throw Error('Invalid stream option: ' + flag);
    options.set(flag, args[i + 1]);
  }
  const patternMode = options.has('--pattern-mode') ? checkPatternMode(options.get('--pattern-mode')) : 'xsd';
  const max = options.get(limitFlag) ?? '10';
  if (!/^\d+$/.test(max) || Number(max) > 2147483647) throw Error('Invalid ' + limitFlag);
  const delimiter = options.get('--delimiter') ?? ',';
  const quote = options.get('--quote') ?? '"';
  if (options.has('--dialect') && (options.has('--delimiter') || options.has('--quote'))) {
    throw Error('Use either --dialect FILE or individual CSV options');
  }
  const dialect = options.has('--dialect') ? decode(await readFile(options.get('--dialect'))) :
    JSON.stringify({delimiter: delimiter === 'tab' ? '\t' : delimiter, quoteChar: quote});
  return {dialect, limit: Number(max), patternMode};
}

function artifactUri(file) {
  const absolute = path.resolve(file);
  const relative = path.relative(process.cwd(), absolute);
  const segments = relative.split(path.sep);
  if (segments[0] === '..' || path.isAbsolute(relative)) return pathToFileURL(absolute).href;
  return segments.map(encodeURIComponent).join('/');
}

async function readReconciliation(source, master, detail, detailKeys) {
  const parent = await readLookupStream(source, master);
  if (!parent.complete) return parent;
  const child = open_reconcile_detail(source, path.basename(detail), detailKeys);
  return readLookupStream(child, detail);
}

// Wait for each write callback before reusing the same bytes. A closed pipe
// can report an error both through the callback and an 'error' event.
async function copyReport(reportPath, output) {
  const input = await open(reportPath, 'r');
  let pipeError;
  const onError = error => { pipeError = error; };
  output.on('error', onError);
  try {
    const bytes = Buffer.allocUnsafe(65536);
    while (true) {
      const {bytesRead} = await input.read(bytes, 0, bytes.length, null);
      if (pipeError) throw pipeError;
      if (!bytesRead) break;
      await new Promise((resolve, reject) => {
        output.write(bytes.subarray(0, bytesRead), error => error ? reject(error) : resolve());
      });
    }
  } finally {
    output.removeListener('error', onError);
    await input.close();
  }
}

async function writeReconciliation(format, keys, trimKeys, master, detail) {
  const directory = await mkdtemp(path.join(tmpdir(), 'moonfriction-export-'));
  const reportPath = path.join(directory, 'report.' + format);
  try {
    const file = await open(reportPath, 'wx', 0o600);
    let result;
    try {
      // Each synchronous callback provides a complete string. Encode once into
      // reusable space, routing oversized records directly to the private file.
      const buffer = Buffer.allocUnsafe(256 * 1024);
      let used = 0;
      const flush = () => {
        if (used) writeFileSync(file.fd, buffer.subarray(0, used));
        used = 0;
      };
      const append = chunk => {
        const size = Buffer.byteLength(chunk);
        if (used + size > buffer.length) flush();
        if (size > buffer.length) writeFileSync(file.fd, chunk);
        else used += buffer.write(chunk, used);
      };
      const source = open_reconcile_export(path.basename(master), keys[0], trimKeys,
        format, artifactUri(master), artifactUri(detail), append);
      result = await readReconciliation(source, master, detail, keys[1]);
      if (!result.complete) throw Error(result.message);
      if (format === 'sarif') append('\n');
      flush();
    } finally {
      await file.close();
    }
    await copyReport(reportPath, process.stdout);
    return result;
  } finally {
    await rm(directory, {recursive:true, force:true});
  }
}

async function loadLookupCsv(file) {
  const full = await realpath(file);
  const bytes = await readPackageFile(path.dirname(full), path.basename(full));
  return open_lookup_csv(path.basename(file), decodeTable(bytes));
}

export async function compareCsvCounts(args, highWaterMark = 65536) {
  const [oldFile, newFile, ...options] = args;
  if (!oldFile || !newFile || oldFile.startsWith('--') || newFile.startsWith('--')) {
    throw Error('Expected OLD.csv and NEW.csv');
  }
  const groups = [];
  const limits = new Map();
  for (let i = 0; i < options.length;) {
    const flag = options[i++];
    // Use the attached form for literal headers such as --id or --min-drop.
    if (flag.startsWith('--group=')) {
      const column = flag.slice('--group='.length);
      if (!column) throw Error('Missing value for --group');
      groups.push(column);
      continue;
    }
    const value = options[i++];
    if (!value || value.startsWith('--')) {
      if (flag === '--group' && value) throw Error('Missing value for --group. For a literal column use --group=' + value);
      throw Error('Missing value for ' + flag);
    }
    if (flag === '--group') {
      groups.push(value);
      continue;
    }
    if (!['--min-drop', '--min-drop-percent'].includes(flag) || limits.has(flag)) {
      throw Error('Unknown or repeated option: ' + flag);
    }
    const percent = flag === '--min-drop-percent';
    const limit = Number(value);
    if (!/^\d+$/.test(value) || limit < (percent ? 0 : 1) || limit > (percent ? 100 : 2147483647)) {
      throw Error('Invalid ' + flag + ': ' + value);
    }
    limits.set(flag, limit);
  }
  if (!groups.length) throw Error('Select at least one grouping column with --group');
  const groupNames = JSON.stringify(groups);
  const sessions = [];
  for (const file of [oldFile, newFile]) {
    const session = open_group_count_csv(file, groupNames);
    let result;
    try {
      result = await readCsvSession(session, file, highWaterMark);
    } catch (error) {
      throw Error(file + ': ' + error.message);
    }
    if (!result.complete) return result;
    sessions.push(session);
  }
  return JSON.parse(compare_group_count_streams(...sessions,
    limits.get('--min-drop') ?? 1, limits.get('--min-drop-percent') ?? 0));
}

async function compareCsvFiles(operation, args) {
  const impact = operation === 'impact';
  const count = impact ? 4 : 2;
  const flags = impact ? ['--parent-key', '--child-key', '--ref'] : ['--key'];
  const files = args.slice(0, count);
  if (files.length !== count || files.some(file => file.startsWith('--'))) {
    throw Error(impact ? 'Expected OLD_PARENT NEW_PARENT OLD_CHILD NEW_CHILD CSV files' :
      'Expected OLD.csv and NEW.csv');
  }
  const columns = new Map(flags.map(flag => [flag, []]));
  for (let i = count; i < args.length; i += 2) {
    const key = args[i], value = args[i + 1];
    if (!columns.has(key) || !value || value.startsWith('--')) {
      throw Error('Expected a column name after ' + flags.join(' or '));
    }
    columns.get(key).push(value);
  }
  for (const [flag, names] of columns) {
    if (!names.length) throw Error('Missing required option ' + flag);
  }
  const handles = await Promise.all(files.map(loadLookupCsv));
  const keys = Array.from(columns.values(), names => JSON.stringify(names));
  const json = impact ? reference_impact_json(...handles, ...keys) : compare_versions_json(...handles, ...keys);
  return JSON.parse(json);
}

async function diagnoseCsvFiles(args) {
  const disk = new Map();
  // All input paths must precede the flags: accept exactly two or four, never three.
  const firstOption = args.findIndex(arg => arg.startsWith('--'));
  const count = firstOption === -1 ? args.length : firstOption;
  const files = args.slice(0, count);
  if (![2, 4].includes(count) || files.some(file => !file)) {
    throw Error('Expected OLD.csv NEW.csv [OLD_CHILD.csv NEW_CHILD.csv]');
  }
  const columns = new Map(['--key', '--group', '--child-key', '--ref'].map(flag => [flag, []]));
  const limits = new Map();
  for (let i = count; i < args.length;) {
    const token = args[i++];
    const eq = token.indexOf('=');
    const flag = eq === -1 ? token : token.slice(0, eq);
    if (columns.has(flag)) {
      const value = eq === -1 ? args[i++] : token.slice(eq + 1);
      if (!value || (eq === -1 && value.startsWith('--'))) {
        throw Error('Missing value for ' + flag + (value ? '. For a literal column use ' + flag + '=' + value : ''));
      }
      columns.get(flag).push(value);
      continue;
    }
    if (eq === -1 && ['--external', '--memory-mib', '--cache-dir', '--temp-dir'].includes(flag)) {
      if (disk.has(flag)) throw Error('Repeated option: ' + flag);
      const value = flag === '--external' ? true : args[i++];
      if (!value || (value !== true && value.startsWith('--'))) throw Error('Missing value for ' + flag);
      disk.set(flag, value);
      continue;
    }
    if (eq !== -1 || !['--min-drop', '--min-drop-percent'].includes(flag) || limits.has(flag)) {
      throw Error('Unknown or repeated option: ' + token);
    }
    const value = args[i++];
    const percent = flag === '--min-drop-percent';
    const limit = Number(value);
    if (!/^\d+$/.test(value ?? '') || limit < (percent ? 0 : 1) || limit > (percent ? 100 : 2147483647)) {
      throw Error('Invalid ' + flag + ': ' + (value ?? 'missing value'));
    }
    limits.set(flag, limit);
  }
  const [keys, groups, child_keys, references] = columns.values();
  if (!keys.length || !groups.length) throw Error('Select at least one column each with --key and --group');
  if (count === 4) {
    if (!child_keys.length || !references.length) throw Error('Child CSV files require both --child-key and --ref');
    if (keys.length !== references.length) throw Error('--key and --ref must select equally many columns');
  } else if (child_keys.length || references.length) {
    throw Error('--child-key and --ref require OLD_CHILD.csv and NEW_CHILD.csv');
  }
  const options = {keys, groups, child_keys, references,
    min_loss: limits.get('--min-drop') ?? 1, min_percent: limits.get('--min-drop-percent') ?? 0};
  if (disk.size) {
    if (!disk.has('--external') || count !== 2) throw Error('External diagnosis requires --external and two input files');
    const {diagnoseExternal} = await import('./diagnose-external.mjs');
    process.exitCode = await diagnoseExternal(files, options, disk);
    return null;
  }
  const handles = await Promise.all(files.map(async file => {
    try {
      return await loadLookupCsv(file);
    } catch (error) {
      throw Error(file + ': ' + error.message);
    }
  }));
  // The API uses empty child options to indicate that the last two handles are placeholders.
  return JSON.parse(diagnose_versions_json(handles[0], handles[1], handles[2] ?? handles[0],
    handles[3] ?? handles[1], JSON.stringify(options)));
}

async function readLookupStream(session, file) {
  const full = await realpath(file);
  const name = path.basename(full);
  const {file: source, size} = await containedFile(path.dirname(full), name);
  if (size > packageFileLimit) throw Error('Resource must be a regular file of at most 16 MiB: ' + name);
  return readCsvSession(session, source, 65536, packageFileLimit);
}

async function reconcileFiles(master, detail, options) {
  const masterKeys = [], detailKeys = [];
  let limit, format;
  let trimKeys = false;
  for (let i = 0; i < options.length;) {
    const flag = options[i++];
    if (flag === '--trim-keys' && !trimKeys) {
      trimKeys = true;
    } else if (flag === '--format' && format === undefined && ['json','csv','sarif'].includes(options[i])) {
      format = options[i++];
    } else if (flag === '--key' && i + 1 < options.length) {
      masterKeys.push(options[i++]);
      detailKeys.push(options[i++]);
    } else if (flag === '--max-examples' && limit === undefined && /^\d+$/.test(options[i] ?? '')) {
      limit = Number(options[i++]);
      if (limit > 2147483647) throw Error('Sample limit is too large');
    } else {
      throw Error('Expected --key MASTER_COLUMN DETAIL_COLUMN, --trim-keys, --format json|csv|sarif or --max-examples N');
    }
  }
  if (!masterKeys.length) throw Error('Select at least one pair with --key MASTER_COLUMN DETAIL_COLUMN');
  const keys = [JSON.stringify(masterKeys), JSON.stringify(detailKeys)];
  if (!format || format === 'json') {
    const source = open_reconcile_master(path.basename(master), keys[0], limit ?? 5, trimKeys);
    const result = await readReconciliation(source, master, detail, keys[1]);
    console.log(JSON.stringify(result, null, 2));
    return result;
  }
  return writeReconciliation(format, keys, trimKeys, master, detail);
}

export async function schemaImpact(oldPath, newPath, csvPath, args = [], highWaterMark = 65536) {
  const {dialect, limit} = await streamOptions(args, '--max-examples');
  const [before, after] = await Promise.all([oldPath, newPath].map(async file => decode(await readFile(file))));
  const session = open_schema_impact_csv(before, after, path.basename(csvPath), dialect, limit);
  return readCsvSession(session, csvPath, highWaterMark);
}

async function readCsvSession(session, csvPath, highWaterMark, byteLimit = Infinity) {
  if (push_csv_chunk(session, '')) {
    const decoder = new TextDecoder('utf-8', {fatal:true});
    let total = 0;
    for await (const bytes of createReadStream(csvPath, {highWaterMark})) {
      total += bytes.length;
      if (total > byteLimit) throw Error('CSV exceeds 16 MiB: ' + path.basename(csvPath));
      if (!push_csv_chunk(session, decoder.decode(bytes, {stream:true}))) break;
    }
    if (push_csv_chunk(session, '')) push_csv_chunk(session, decoder.decode());
  }
  const report = JSON.parse(finish_csv_stream(session));
  if (report.errors?.some(e => e.code === 'unsupported' && e.field === 'dialect')) {
    throw Error(report.errors[0].message);
  }
  return report;
}

function packageOptions(options, planning = false, validating = false) {
  let compatFrictionless, referenceFrictionless = false, patternMode;
  const hidden = [];
  let analyze = false, countsFile;
  let allowRemote = false;
  let profileSchemas;
  for (let index = 0; index < options.length; index++) {
    const option = options[index];
    if (option === '--allow-remote' && !allowRemote) {
      allowRemote = true;
    } else if (validating && ['--strict', '--compat-frictionless', '--reference-frictionless'].includes(option) &&
               compatFrictionless === undefined) {
      compatFrictionless = option !== '--strict';
      referenceFrictionless = option === '--reference-frictionless';
    } else if (validating && option === '--pattern-mode' && patternMode === undefined) {
      patternMode = checkPatternMode(options[++index]);
    } else if (validating && option === '--bind-hidden' &&
               options[index + 1] && !options[index + 1].startsWith('--')) {
      hidden.push(options[++index]);
    } else if (planning && option === '--analyze' && !analyze && !countsFile) {
      analyze = true;
    } else if (planning && option === '--counts' && !countsFile && !analyze &&
               options[index + 1] && !options[index + 1].startsWith('--')) {
      countsFile = options[++index];
    } else if (option === '--profile-schemas' && !profileSchemas &&
               options[index + 1] && !options[index + 1].startsWith('--')) {
      profileSchemas = options[++index];
    } else {
      throw Error('Invalid command arguments');
    }
  }
  return {allowRemote, profileSchemas, analyze, countsFile, compatFrictionless, referenceFrictionless, patternMode, hidden: hidden.length ? hidden : undefined};
}

// Preserve the Node error field for existing automation. Validation failures
// caused by the host also expose the same stderr fields as the native CLI.
function validationFailure(error) {
  console.error(JSON.stringify({ok:false, complete:false, message:error.message, error:error.message}));
  process.exitCode = 2;
}

if (isCli) {
  const [command,file,...args]=process.argv.slice(2);
  const [destination] = args;
  if (command === 'csv' && ['events', 'lineage', 'trace', 'manifest', 'monitor', 'evidence', 'delta', 'code-drift'].includes(file)) {
    try {
      const run = file === 'events' ? (await import('./events.mjs')).auditEvents :
        file === 'code-drift' ? (await import('./code-drift.mjs')).auditCodes :
        file === 'lineage' ? (await import('./trace.mjs')).lineageCsv :
        file === 'evidence' ? (await import('./evidence.mjs')).evidenceCsv :
        file === 'delta' ? (await import('./row-changes.mjs')).changesCsv :
        file === 'monitor' ? (await import('./monitor.mjs')).monitorCsv : file === 'trace' ? (await import('./trace.mjs')).traceCsv : (await import('./manifest.mjs')).manifestCsv;
      const {report, exitCode} = await run(args);
      if (report) console.log(JSON.stringify(report, null, 2));
      process.exitCode = exitCode;
    } catch (error) {
      console.error(JSON.stringify({ok:false, complete:false, message:error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'csv' && (file === 'counts' || file === 'diagnose')) {
    try {
      const result = await (file === 'counts' ? compareCsvCounts(args) : diagnoseCsvFiles(args));
      if (result === null) { /* External diagnosis streamed the report. */ } else {
      const output = result.complete ? process.stdout : process.stderr;
      output.write(JSON.stringify(result, null, 2) + '\n');
      process.exitCode = result.complete ? (result.ok ? 0 : 1) : 2;
      }
    } catch (error) {
      console.error(JSON.stringify({ok:false, complete:false, message:error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'csv' && (file === 'diff' || file === 'impact')) {
    try {
      const report = await compareCsvFiles(file, args);
      if (!report.complete) throw Error(report.message);
      console.log(JSON.stringify(report, null, 2));
      process.exitCode = report.ok ? 0 : 1;
    } catch (error) {
      console.error(JSON.stringify({ok: false, complete: false, message: error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'csv' && file === 'normalize') {
    try {
      const [input, output, ...options] = args;
      const report = await normalizeCsv(input, output, options);
      console.log(JSON.stringify(report));
      process.exitCode = report.ok ? 0 : 1;
    } catch (error) {
      console.error(JSON.stringify({ok:false,complete:false,error:error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'schema' && file === 'diff' && args.length === 2) {
    try {
      const [oldText, newText] = await Promise.all(args.map(async f => decode(await readFile(f))));
      const result = schema_diff_json(oldText, newText);
      console.log(result);
      process.exitCode = JSON.parse(result).ok ? 0 : 1;
    } catch (error) {
      console.error(JSON.stringify({ok:false,error:error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'schema' && file === 'impact' && args.length >= 3) {
    try {
      const [before, after, csv, ...options] = args;
      const report = await schemaImpact(before, after, csv, options);
      console.log(JSON.stringify(report, null, 2));
      process.exitCode = report.complete ? (report.ok ? 0 : 1) : 2;
    } catch (error) {
      console.error(JSON.stringify({ok: false, complete: false, error: error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'reconcile' && file && destination) {
    try {
      const result = await reconcileFiles(file, destination, args.slice(1));
      process.exitCode = result.complete ? (result.ok ? 0 : 1) : 2;
    } catch (error) {
      console.error(JSON.stringify({ok:false, complete:false, message:error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'plan' && file) {
    try {
      const options = packageOptions(args,true);
      let report;
      if (options.analyze) {
        report = (await loadBundle(file,options)).report;
      } else {
        const prepared = await prepareBundle(file,options);
        if (prepared.report) report = prepared.report;
        else {
          const counts = options.countsFile ? decode(await readFile(options.countsFile)).trim() : '';
          if (options.countsFile && !counts) throw Error('Expected a JSON object of integer row counts');
          report = JSON.parse(prepared.relationships('',counts));
        }
      }
      console.log(JSON.stringify(report,null,2));
      process.exitCode = report.ok ? 0 : 1;
    } catch (error) {
      console.error(JSON.stringify({ok:false,error:error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'index') {
    try {
      const {indexCommand} = await import('./index-snapshot.mjs');
      const report = await indexCommand(file,args,prepareBundle,containedFile);
      console.log(JSON.stringify(report));
      process.exitCode = report.ok ? 0 : 1;
    } catch (error) {
      console.error(JSON.stringify({ok:false,complete:false,error:error.message}));
      process.exitCode = 2;
    }
  } else if (command === 'validate-external' && file) {
    try {
      const {externalOptions, validateExternal} = await import('./external.mjs');
      const options = externalOptions(args);
      const prepared = await prepareBundle(file, options);
      const report = prepared.report ? {...prepared.report,complete:false} :
        await validateExternal(prepared, options, containedFile);
      console.log(JSON.stringify(report));
      process.exitCode = report.ok ? 0 : 1;
    } catch (error) {
      validationFailure(error);
    }
  } else if (['inspect-package', 'export-package'].includes(command) && file) {
    try {
      const exporting = command === 'export-package';
      const options = exporting ? args.slice(1) : args;
      if (exporting && (!destination || destination.startsWith('--'))) {
        throw Error('Expected export destination');
      }
      const bundle = await loadDataPackage(file, exporting, packageOptions(options));
      if (exporting && bundle.report.ok) await exportBundle(bundle, destination);
      console.log(JSON.stringify(bundle.report, null, 2));
      process.exitCode = bundle.report.ok ? 0 : 1;
    } catch (error) {
      console.error(JSON.stringify({ok:false,error:error.message}));
      process.exitCode = 2;
    }
  } else if(!['inspect','validate','export','validate-json','validate-stream'].includes(command)||!file||((command==='export'||command==='validate-json'||command==='validate-stream')&&!destination)){
    console.error('Usage: node scripts/cli.mjs schema diff OLD.json NEW.json\n       node scripts/cli.mjs csv counts OLD.csv NEW.csv --group COLUMN [--group COLUMN ...] [--min-drop N] [--min-drop-percent N]\n       node scripts/cli.mjs csv diagnose OLD.csv NEW.csv [OLD_CHILD.csv NEW_CHILD.csv] --key COLUMN --group COLUMN [--child-key COLUMN --ref COLUMN] [--min-drop N] [--min-drop-percent N]\n       node scripts/cli.mjs csv diagnose OLD.csv NEW.csv --key COLUMN --group COLUMN --external [--memory-mib N] [--cache-dir DIR] [--temp-dir DIR]\n       node scripts/cli.mjs csv events MASTER.csv DETAILS.csv RULE.json [--previous OLD_MASTER.csv OLD_DETAILS.csv [--require-coverage]]\n       node scripts/cli.mjs csv lineage PLAN.json [--external [--memory-mib N] [--temp-dir DIR] [--max-examples N] [--events NEW.jsonl] [--state-dir DIR [--changes FILE --expect-changes SHA256]]]\n       node scripts/cli.mjs csv trace PLAN.json [--external] [--memory-mib N] [--temp-dir DIR]\n       node scripts/cli.mjs csv evidence PLAN.json\n       node scripts/cli.mjs csv delta create BEFORE.csv AFTER.csv OUTPUT.json\n       node scripts/cli.mjs csv monitor PLAN.json [--external [--state-dir DIR [--row-delta [--changes FILE --expect-changes SHA256]]]] [--memory-mib N] [--temp-dir DIR] [--history DIR] [--expect-history SHA256] [--fail-on-history]\n       node scripts/cli.mjs csv manifest create SOURCE.csv MANIFEST.json --batch-id ID --key COLUMN --group COLUMN [--external] [--memory-mib N] [--temp-dir DIR]\n       node scripts/cli.mjs csv manifest verify MANIFEST.json RECEIVED.csv [--manifest-sha256 HASH] [--external] [--memory-mib N] [--temp-dir DIR]\n       node scripts/cli.mjs csv diff OLD.csv NEW.csv --key COLUMN [--key COLUMN ...]\n       node scripts/cli.mjs csv code-drift OLD.csv NEW.csv REFERENCES.csv --code COLUMN --owner COLUMN --ref COLUMN --expected COLUMN [--max-examples N]\n       node scripts/cli.mjs csv impact OLD_PARENT NEW_PARENT OLD_CHILD NEW_CHILD --parent-key COLUMN --child-key COLUMN --ref COLUMN\n       node scripts/cli.mjs csv normalize INPUT.csv OUTPUT.csv [--dialect FILE | --recover-quotes]\n       node scripts/cli.mjs reconcile MASTER.csv DETAIL.csv --key MASTER_COLUMN DETAIL_COLUMN [--max-examples N] [--trim-keys] [--format json|csv|sarif]\n       node scripts/cli.mjs schema impact OLD.json NEW.json DATA.csv [--max-examples N] [--dialect FILE]\n       node scripts/cli.mjs plan PACKAGE [--analyze | --counts FILE] [--allow-remote] [--profile-schemas FILE]\n       node scripts/cli.mjs index build|update|validate|verify ...\n       node scripts/cli.mjs inspect datapackage.json\n       node scripts/cli.mjs validate datapackage.json [--strict | --compat-frictionless | --reference-frictionless] [--pattern-mode xsd|python] [[--allow-remote] [--profile-schemas FILE] | --bind-hidden EXACT_PATH ...]\n       node scripts/cli.mjs inspect-package datapackage.json [--allow-remote] [--profile-schemas FILE]\n       node scripts/cli.mjs export-package datapackage.json DESTINATION [--allow-remote] [--profile-schemas FILE]\n       node scripts/cli.mjs export datapackage.json DESTINATION [--preserve-partial | [--portable-dates] [--portable-patterns | --python-patterns] [--normalize-pattern-blocks] | [--allow-remote] [--profile-schemas FILE]]\n       node scripts/cli.mjs validate-json datapackage.json RESOURCE=FILE.json ...\n       node scripts/cli.mjs validate-external PACKAGE [--strict | --compat-frictionless | --reference-frictionless] [--pattern-mode xsd|python] [--memory-mib N] [--max-errors N] [--temp-dir DIR]\n       node scripts/cli.mjs validate-stream SCHEMA.json DATA.csv [--pattern-mode xsd|python] [--max-errors N] [--dialect FILE | --delimiter TEXT --quote CHAR]');process.exitCode=2;
  }else{
    try{
      let bundle;
      if (command === 'validate-stream') {
        bundle = {report: await validateStream(file, args[0], args.slice(1))};
      } else if (command === 'validate-json') {
        bundle = {report: await checkJsonFiles(file, args)};
      } else {
        const options = command === 'export' ? args.slice(1) : args;
        function exportFlag(flag) {
          const i = options.indexOf(flag);
          if (command !== 'export' || i === -1) return false;
          options.splice(i, 1);
          return true;
        }
        const portableDates = exportFlag('--portable-dates');
        const preservePartial = exportFlag('--preserve-partial');
        const portablePatterns = exportFlag('--portable-patterns');
        const pythonPatterns = exportFlag('--python-patterns');
        const normalizePatternBlocks = exportFlag('--normalize-pattern-blocks');
        if ((command === 'inspect' && options.length > 0) ||
            (command === 'export' && destination.startsWith('--'))) {
          throw Error('Invalid command arguments');
        }
        bundle = command === 'inspect'
          ? await loadDescriptor(file, true)
          : await loadBundle(file, {...packageOptions(options, false, command === 'validate'),
              portableDates, portablePatterns, pythonPatterns, normalizePatternBlocks, preservePartial, validationOnly: command === 'validate', exporting: command === 'export'});
      }
      if(command==='export'&&bundle.report.ok) await exportBundle(bundle,destination);
      console.log(JSON.stringify(bundle.report,null,2));process.exitCode=bundle.report.ok?0:1;
    } catch (error) {
      validationFailure(error);
    }
  }
}
