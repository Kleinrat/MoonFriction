// File access and plan shape belong to the host. All pairing, authorization,
// conflict detection and direct downstream attribution live in MoonBit.
import {createHash} from 'node:crypto';
import {realpath} from 'node:fs/promises';
import path from 'node:path';
import {shape, columns, relativePath, readRegular} from './trace.mjs';
import {open_lookup_csv, csv_evidence_json} from '../_build/js/release/build/src/api/api.js';

const MiB = 1024 * 1024;
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const decode = (bytes, ignoreBOM = false) =>
  new TextDecoder('utf-8', {fatal: true, ignoreBOM}).decode(bytes);

// JSON.parse keeps only the last occurrence of a member. A second approvals
// list or a repeated ticket must not silently replace the original. Count
// object members outside strings after the native parser has checked syntax.
function parsePlan(text) {
  let members = 0;
  const plan = JSON.parse(text, (_, value) => {
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      members += Object.keys(value).length;
    }
    return value;
  });
  let quoted = false;
  for (let i = 0; i < text.length; ++i) {
    if (quoted && text[i] === '\\') ++i;
    else if (text[i] === '"') quoted = !quoted;
    else if (!quoted && text[i] === ':') --members;
  }
  if (members !== 0) throw Error('Repeated JSON field in evidence plan');
  return plan;
}

function validate(plan) {
  const fields = ['before', 'after', 'keys', 'identity', 'approvals'];
  if (plan?.related !== undefined) fields.push('related');
  shape(plan, fields, 'Evidence plan');
  relativePath(plan.before, 'Before');
  relativePath(plan.after, 'After');
  columns(plan.keys, 'Business key');
  if (!Array.isArray(plan.identity) || plan.identity.length) {
    columns(plan.identity, 'Permanent identity');
  }
  if (!Array.isArray(plan.approvals)) throw Error('Expected an array of approvals');
  for (const approval of plan.approvals) {
    shape(approval, ['kind', 'before', 'after', 'identity', 'ticket'], 'Approval');
  }
  if (plan.related !== undefined) {
    shape(plan.related, ['before', 'after', 'keys', 'references'], 'Related table');
    relativePath(plan.related.before, 'Related before');
    relativePath(plan.related.after, 'Related after');
    columns(plan.related.keys, 'Related key');
    columns(plan.related.references, 'Reference');
  }
}

export async function evidenceCsv(args) {
  if (args.length !== 1 || !args[0] || args[0].startsWith('--')) {
    throw Error('Usage: csv evidence PLAN.json');
  }
  const file = await realpath(args[0]);
  const base = path.dirname(file);
  const bytes = await readRegular(file, MiB, 'Evidence plan');
  const plan = parsePlan(decode(bytes));
  validate(plan);
  const {before, after, keys, identity, approvals, related} = plan;
  const inputs = {};
  async function load(role, relative) {
    const csv = await realpath(path.resolve(base, relative));
    const resolved = path.relative(base, csv);
    if (resolved === '..' || resolved.startsWith('..' + path.sep) || path.isAbsolute(resolved)) {
      throw Error('CSV escapes evidence directory: ' + relative);
    }
    const data = await readRegular(csv, 16 * MiB, relative);
    inputs[role] = {path: relative, sha256: sha256(data)};
    return open_lookup_csv(relative, decode(data, true));
  }
  const left = await load('before', before);
  const right = await load('after', after);
  const oldChild = related ? await load('related_before', related.before) : left;
  const newChild = related ? await load('related_after', related.after) : right;
  const options = {keys, identity, approvals, child_keys: related?.keys ?? [],
    references: related?.references ?? []};
  const report = JSON.parse(csv_evidence_json(left, right, oldChild, newChild, JSON.stringify(options)));
  if (!report.complete) throw Error(report.message);
  report.plan_sha256 = sha256(bytes);
  report.inputs = inputs;
  return {report, exitCode: report.ok ? 0 : 1};
}
