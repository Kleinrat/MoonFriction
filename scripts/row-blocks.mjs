// Positional delta for an indexed CSV, or validateBefore for a raw pair. The caller must
// discard staged changes on fallback, exception or source fingerprint mismatch.
import {createHash} from 'node:crypto';
import {open, stat} from 'node:fs/promises';
import {open_record_scan, push_csv_chunk, finish_csv_stream, row_change_limit}
  from '../_build/js/release/build/src/api/api.js';

const blockRows = 256;
const leaf = Buffer.of(0), branch = Buffer.of(1);
const join = (left, right) => createHash('sha256').update(branch).update(left).update(right).digest();

// Header first, then raw 256-record leaves (terminators included). Retain
// only the pending left subtree at each height. Promote unpaired nodes.
class Merkle {
  levels = [];
  add(bytes) {
    const hash = createHash('sha256').update(leaf).update(bytes).digest();
    let i = 0, node = hash;
    while (this.levels[i]) {
      node = join(this.levels[i], node);
      this.levels[i++] = null;
    }
    this.levels[i] = node;
    return hash;
  }
  root() {
    let root;
    for (const node of this.levels) if (node) root = root ? join(node, root) : node;
    return root.toString('hex');
  }
}

class Fallback extends Error {}

// Only locate candidate record boundaries. For valid default-dialect CSV,
// doubled quotes preserve parity and CRLF counts as one physical newline.
// MoonBit checks all syntax and row widths on every untrusted block.
// The returned bytes alias the input buffer until the generator advances.
async function* blocks(file, limit) {
  if (!(await stat(file)).isFile()) throw Error('Expected a regular CSV file: ' + file);
  const handle = await open(file, 'r');
  try {
    const before = await handle.stat({bigint:true});
    if (!before.isFile()) throw Error('Expected a regular CSV file: ' + file);
    const hash = createHash('sha256'), tree = new Merkle();
    const buf = Buffer.allocUnsafe(Math.min(1024 * 1024, 4 * limit) + 2);
    let size = 0, end = 0, start = 0, pos = 0, record = 0, eof = false;
    let header = true, quoted = false, first = 1, line = 1, count = 0;
    for (;;) {
      if (!eof && (pos === end || (pos + 1 === end && buf[pos] === 13))) {
        if (start) {
          buf.copy(buf, 0, start, end);
          pos -= start;
          record -= start;
          end -= start;
          start = 0;
        }
        if (end === buf.length) throw new Fallback('block_too_large');
        const {bytesRead} = await handle.read(buf, end, buf.length - end);
        hash.update(buf.subarray(end, end + bytesRead));
        end += bytesRead;
        size += bytesRead;
        eof = bytesRead === 0;
      }
      // Hold a final CR for one byte of lookahead across reads.
      const stop = !eof && buf[end - 1] === 13 ? end - 1 : end;
      const target = header ? 1 : blockRows;
      while (pos < stop) {
        const byte = buf[pos++];
        if (byte === 34) quoted = !quoted;
        if (byte !== 10 && byte !== 13) continue;
        if (byte === 13 && pos < end && buf[pos] === 10) pos++;
        if (line > 2147483647) throw new Fallback('line_limit');
        line++;
        if (quoted) continue;
        // The prior index may have been built with a larger record limit.
        // Bytes bound Unicode scalar count from above, including the newline.
        if (pos - record > limit) throw new Fallback('record_too_large');
        record = pos;
        if (++count === target) break;
      }
      if (eof && pos === end && record < pos) {
        if (quoted) throw new Fallback('unterminated_quote');
        if (line > 2147483647) throw new Fallback('line_limit');
        if (pos - record > limit) throw new Fallback('record_too_large');
        count++;
        record = pos;
      }
      if (count === target || (eof && count)) {
        const bytes = buf.subarray(start, pos);
        yield {bytes, hash:tree.add(bytes), first, count, lines:line - first};
        header = false;
        start = pos;
        first = line;
        count = 0;
      }
      if (eof && pos === end) break;
    }
    if (header) throw new Fallback('missing_header');
    const after = await handle.stat({bigint:true});
    if (BigInt(size) !== before.size || before.size !== after.size ||
        before.mtimeNs !== after.mtimeNs || before.ctimeNs !== after.ctimeNs)
      throw Error('Source changed during CSV scan: ' + file);
    return {sha256:hash.digest('hex'), root:tree.root()};
  } finally {
    await handle.close();
  }
}

function decode(bytes, header) {
  try {
    // Only a BOM at byte zero of the file is a signature.
    return new TextDecoder('utf-8', {fatal:true, ignoreBOM:!header}).decode(bytes);
  } catch {
    throw new Fallback('invalid_utf8');
  }
}

function readHeader(file, limit, block) {
  let text = decode(block.bytes, true), cells;
  const parser = open_record_scan(file, limit, names => { cells = names; }, () => {});
  push_csv_chunk(parser, text);
  const report = JSON.parse(finish_csv_stream(parser));
  if (!report.complete || !cells || report.rows) throw new Fallback('invalid_header');
  // Prevent a leading empty record in a later block pairing with this CR.
  if (text.endsWith('\r')) text += '\n';
  return {file, limit, text, cells, lines:block.lines};
}

function parse(header, block, collect = true) {
  if (!block) return [];
  const rows = [], offset = block.first - 1 - header.lines;
  const parser = open_record_scan(header.file, header.limit, () => {}, (cells, lo, hi) => {
    if (collect) rows.push({cells, lo:lo + offset, hi:hi + offset});
  });
  push_csv_chunk(parser, header.text);
  push_csv_chunk(parser, decode(block.bytes, false));
  const report = JSON.parse(finish_csv_stream(parser));
  if (!report.complete || report.rows !== block.count) throw new Fallback('invalid_csv');
  return rows;
}

const sameCells = (a, b) => a.length === b.length && a.every((cell, i) => cell === b[i]);

export async function diffBlocks(before, after, {
  memoryMiB = 4, onHeader, onChange, oldRows, maximumChanges = 100000, validateBefore = false,
}) {
  if (!Number.isInteger(memoryMiB) || memoryMiB < 1 || memoryMiB > 256)
    throw Error('Invalid CSV buffer size');
  if ((oldRows != null && (!Number.isInteger(oldRows) || oldRows < 0 || oldRows > 2147483647)) ||
      !Number.isSafeInteger(maximumChanges) || maximumChanges < 0)
    throw Error('Invalid row delta limit');
  const limit = memoryMiB * 65536;
  const max = Math.min(maximumChanges, row_change_limit(oldRows ?? 2147483647));
  const left = blocks(before, limit), right = blocks(after, limit);
  const result = {
    fallback:null, before_sha256:null, after_sha256:null, old_rows:0, new_rows:0,
    old_root:null, new_root:null, skipped_blocks:0, parsed_blocks:0, changed_rows:0,
  };
  try {
    const a = readHeader(before, limit, (await left.next()).value);
    const b = readHeader(after, limit, (await right.next()).value);
    if (!sameCells(a.cells, b.cells)) throw new Fallback('header_changed');
    onHeader(a.cells);
    let x, y;
    for (;;) {
      if (!x?.done) x = await left.next();
      if (!y?.done) y = await right.next();
      if (x.done && y.done) break;
      const prev = x.done ? null : x.value, next = y.done ? null : y.value;
      const base = Math.max(result.old_rows, result.new_rows);
      result.old_rows += prev?.count ?? 0;
      result.new_rows += next?.count ?? 0;
      if (prev && next && prev.first === next.first && prev.hash.equals(next.hash)) {
        // A producer has no verified index. Validate the original once and
        // skip only its byte-identical counterpart in the new file.
        if (validateBefore) parse(a, prev, false);
        result.skipped_blocks++;
        continue;
      }
      result.parsed_blocks++;
      const old = parse(a, prev), current = parse(b, next);
      for (let i = 0; i < Math.max(old.length, current.length); i++) {
        const p = old[i] ?? null, q = current[i] ?? null;
        if (p && q && p.lo === q.lo && p.hi === q.hi && sameCells(p.cells, q.cells)) continue;
        if (++result.changed_rows > max) throw new Fallback('too_many_changes');
        onChange(base + i + 1, p, q);
      }
    }
    if (oldRows != null && oldRows !== result.old_rows) throw new Fallback('prior_rows_mismatch');
    if (result.changed_rows > row_change_limit(result.old_rows)) throw new Fallback('too_many_changes');
    return {...result, before_sha256:x.value.sha256, after_sha256:y.value.sha256,
      old_root:x.value.root, new_root:y.value.root};
  } catch (error) {
    if (!(error instanceof Fallback)) throw error;
    return {...result, fallback:error.message};
  } finally {
    await Promise.all([left.return(), right.return()]);
  }
}
