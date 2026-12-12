import { createHash } from 'node:crypto';
import { open, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { open_lookup_csv, create_csv_manifest_json, verify_csv_manifest_json } from '../_build/js/release/build/src/api/api.js';

const format = 'moonfriction.csv-delivery-manifest.v1';
const sha256 = value => createHash('sha256').update(value).digest('hex');
const jsonHash = value => sha256(JSON.stringify(value));
const text = bytes => new TextDecoder('utf-8', {fatal:true}).decode(bytes);
const csvText = bytes => new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
const csvLimit = 16 * 1024 * 1024;
const manifestLimit = 64 * 1024 * 1024;

async function readLimited(file, limit) {
  const handle = await open(file, 'r');
  try {
    const info = await handle.stat();
    if (!info.isFile() || info.size > limit) {
      throw Error('Expected a regular file of at most ' + (limit / 1048576) + ' MiB: ' + file);
    }
    const data = Buffer.alloc(info.size + 1);
    let offset = 0;
    // An extra byte detects concurrent growth without an unbounded read.
    while (offset < data.length) {
      const {bytesRead} = await handle.read(data, offset, data.length - offset, offset);
      if (!bytesRead) break;
      offset += bytesRead;
    }
    if (offset !== info.size) throw Error('File size changed during read: ' + file);
    return data.subarray(0, offset);
  } finally {
    await handle.close();
  }
}
const digest = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const names = value => Array.isArray(value) && value.length && value.every(v => typeof v === 'string' && v.trim());
const strings = value => Array.isArray(value) && value.every(v => typeof v === "string");
const boundedInt = value => Number.isInteger(value) && value >= 0 && value <= 2147483647;
const isObject = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const shape = (object, properties) => isObject(object) &&
  Object.keys(object).length === properties.length &&
  properties.every(key => Object.hasOwn(object, key));

function unwrap(raw) {
  const result = JSON.parse(raw);
  if (!result.complete) throw Error(result.message);
  return result;
}

function snapshot(file, bytes, keys, groups, producer) {
  const parsed = unwrap(create_csv_manifest_json(
    open_lookup_csv(path.basename(file), csvText(bytes)),
    JSON.stringify(keys), JSON.stringify(groups), producer
  )).report;
  return {
    ...parsed,
    records: parsed.records.map(({values, ...record}) => ({
      ...record,
      value_sha256: jsonHash(values)
    }))
  };
}

function parseOptions(args, allowed) {
  const result = new Map();
  for (let i = 0; i < args.length;) {
    const [flag, attached] = args[i++].split(/=(.*)/s, 2);
    const value = attached ?? args[i++];
    if (!allowed.includes(flag)) throw Error('Unknown manifest option: ' + flag);
    if (!value || (attached === undefined && value.startsWith('--'))) {
      throw Error('Missing value for ' + flag);
    }
    const values = result.get(flag) ?? [];
    if (values.length && flag !== '--group' && flag !== '--key') {
      throw Error('Repeated manifest option: ' + flag);
    }
    values.push(value);
    result.set(flag, values);
  }
  return result;
}

function validateEnvelope(envelope, pin) {
  if (!shape(envelope, ['format', 'payload', 'manifest_sha256']) ||
    envelope.format !== format || !digest(envelope.manifest_sha256)) {
    throw Error('Unsupported or invalid manifest envelope');
  }
  if (jsonHash(envelope.payload) !== envelope.manifest_sha256) {
    throw Error('Manifest payload SHA-256 mismatch');
  }
  if (pin && pin !== envelope.manifest_sha256) {
    throw Error('Manifest SHA-256 does not match the trusted producer pin');
  }
  const p = envelope.payload;
  if (!shape(p, ['batch_id', 'source_name', 'file_sha256', 'file_bytes', 'snapshot']) ||
    typeof p.batch_id !== 'string' || !p.batch_id.trim() ||
    typeof p.source_name !== 'string' || !p.source_name.trim() ||
    !digest(p.file_sha256) ||
    !Number.isSafeInteger(p.file_bytes) || p.file_bytes < 0) {
    throw Error('Invalid manifest producer metadata');
  }
  const s = p.snapshot;
  if (!shape(s, ['header','keys','groups','value_columns','row_count','partitions','records']) ||
    !names(s.header) || !names(s.keys) || !names(s.groups) ||
    !strings(s.value_columns) || !boundedInt(s.row_count) ||
    !Array.isArray(s.records) || !Array.isArray(s.partitions) ||
    !s.records.every(r => shape(r, ['key','group','lines','value_sha256']) &&
      strings(r.key) && strings(r.group) && digest(r.value_sha256) &&
      Array.isArray(r.lines) && r.lines.length === 2 && r.lines.every(boundedInt)) ||
    !s.partitions.every(g => shape(g, ['group','count']) &&
      strings(g.group) && boundedInt(g.count) && g.count > 0)) {
    throw Error('Invalid manifest snapshot structure');
  }
  let lastEnd = 1 + s.header.reduce((n,c) => n + (c.match(/\r\n|\r|\n/g)?.length ?? 0), 0);
  for (const {lines:[lo,hi]} of s.records) {
    if (lo!==lastEnd+1 || hi<lo) throw Error('Invalid manifest physical line span');
    lastEnd=hi;
  }
  if (lastEnd>p.file_bytes) throw Error('Physical lines exceed producer file bytes');
  // MoonBit separately validates selected columns, record identities/spans
  // and recomputes the complete partition ledger before any diagnosis.
  return p;
}

export async function manifestCsv(args) {
  if (args.includes('--external')) {
    return (await import('./manifest-external.mjs')).manifestExternal(args, parseOptions);
  }
  const [operation, first, second, ...options] = args;
  if (!first || !second || first.startsWith('--') || second.startsWith('--')) {
    throw Error('Expected csv manifest create SOURCE.csv MANIFEST.json or csv manifest verify MANIFEST.json RECEIVED.csv');
  }
  if (operation === 'create') {
    if (!path.basename(first).trim()) throw Error('Empty producer source name');
    const config = parseOptions(options, ['--batch-id','--key','--group']);
    const batch = config.get('--batch-id')?.[0];
    const keys = config.get('--key');
    const groups = config.get('--group');
    if (!batch?.trim() || !names(keys) || !names(groups)) {
      throw Error('Manifest creation requires --batch-id ID --key COLUMN --group COLUMN');
    }
    const bytes = await readLimited(first, csvLimit);
    const payload = {
      batch_id: batch,
      source_name: path.basename(first),
      file_sha256: sha256(bytes),
      file_bytes: bytes.length,
      snapshot: snapshot(first, bytes, keys, groups, true)
    };
    const manifest = {format, payload, manifest_sha256:jsonHash(payload)};
    // An existing manifest may be trusted historical input. Never overwrite it.
    const output = Buffer.from(JSON.stringify(manifest, null, 2) + '\n');
    if (output.length > manifestLimit) throw Error('Created manifest exceeds the 64 MiB limit');
    await writeFile(second, output, {flag:'wx'});
    return {report:{
      ok:true, complete:true, manifest:second, batch_id:batch,
      row_count:payload.snapshot.row_count, partitions:payload.snapshot.partitions,
      file_sha256:payload.file_sha256, manifest_sha256:manifest.manifest_sha256
    }, exitCode:0};
  }
  if (operation === 'verify') {
    const config = parseOptions(options,['--manifest-sha256']);
    const pin = config.get('--manifest-sha256')?.[0];
    if (pin !== undefined && !digest(pin)) throw Error('Expected lowercase SHA-256 manifest pin');
    const envelope = JSON.parse(text(await readLimited(first, manifestLimit)));
    const payload = validateEnvelope(envelope, pin);
    const bytes = await readLimited(second, csvLimit);
    const s = payload.snapshot;
    const received = snapshot(second, bytes, s.keys, s.groups, false);
    const comparison = unwrap(verify_csv_manifest_json(
      JSON.stringify(s), JSON.stringify(received)
    ));
    const received_sha256 = sha256(bytes);
    const file_match = received_sha256 === payload.file_sha256;
    if (file_match && bytes.length !== payload.file_bytes) {
      throw Error('Manifest byte count disagrees with producer digest');
    }
    // A digest/size-matched file is necessarily the producer input; reject an
    // internally inconsistent manifest even if its own checksum was regenerated.
    if (file_match && JSON.stringify(s) !== JSON.stringify(received)) {
      // Re-ordered JSON members are semantically harmless: compare fixed shapes.
      const normalize = v => Array.isArray(v) ? v.map(normalize)
        : isObject(v) ? Object.fromEntries(Object.keys(v).sort().map(k => [k, normalize(v[k])])) : v;
      if (JSON.stringify(normalize(s)) !== JSON.stringify(normalize(received))) {
        throw Error('Manifest snapshot disagrees with producer bytes');
      }
    }
    const ok = file_match && comparison.ok;
    const report = {
      ok, complete:true,
      batch_id:payload.batch_id, source_name:payload.source_name,
      manifest_sha256:envelope.manifest_sha256,
      integrity_pin_checked:pin !== undefined,
      file_match, source_file_sha256:payload.file_sha256, received_file_sha256:received_sha256,
      expected_file_bytes:payload.file_bytes, received_file_bytes:bytes.length,
      report:comparison.report
    };
    return {report, exitCode:ok?0:1};
  }
  throw Error('Expected manifest create or verify');
}
