import {closeSync, mkdtempSync, openSync, readSync, rmSync, unlinkSync, writeSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {join} from 'node:path';
import {StringDecoder} from 'node:string_decoder';
import {sort_disk_block, merge_disk_runs} from '../_build/js/release/build/src/api/api.js';

const block = 64 * 1024;
const fanIn = 8;

export function reader(run, maxLine) {
  const fd = openSync(run.path, 'r');
  const buffer = Buffer.allocUnsafe(block);
  const decoder = new StringDecoder('utf8');
  const hash = createHash('sha256');
  let text = '', offset = 0, ended = false;
  return {
    close: () => closeSync(fd),
    next() {
      if (ended) return '';
      const parts = [];
      let partial = 0;
      for (;;) {
        const end = text.indexOf('\n', offset);
        if (end !== -1) {
          const tail = text.slice(offset, end);
          offset = end + 1;
          if (partial + tail.length > maxLine) throw Error('Oversized or damaged external sort record');
          if (!parts.length && !tail) throw Error('Empty external sort record');
          return parts.length ? parts.join('') + tail : tail;
        }
        if (offset < text.length) {
          partial += text.length - offset;
          if (partial > maxLine) throw Error('Oversized or damaged external sort record');
          parts.push(text.slice(offset));
        }
        const size = readSync(fd, buffer, 0, block, null);
        if (!size) {
          if (parts.length || decoder.end() || hash.digest('hex') !== run.hash)
            throw Error('Incomplete or damaged external sort run');
          ended = true;
          return '';
        }
        const bytes = buffer.subarray(0, size);
        hash.update(bytes);
        text = decoder.write(bytes);
        offset = 0;
      }
    }
  };
}

// At most seven waiting runs per level. All temporary files belong to this invocation.
export class SpillStore {
  constructor(parent, budget) {
    this.dir = mkdtempSync(join(parent, 'moonfriction-sort-'));
    this.budget = budget;
    // Flatten projected keys as they arrive, before the sort can keep source
    // chunks and intermediate concatenations alive. Grow only on demand.
    this.arena = Buffer.allocUnsafe(Math.min(block, budget));
    this.ends = [];
    this.used = 0;
    this.charge = 0;
    this.levels = [];
    this.serial = 0;
    this.disk = 0;
    this.stats = {runs:0, merges:0, peakTempBytes:0};
  }

  add(line) {
    const cost = 64 + 2 * line.length;
    if (cost > this.budget) throw Error('A projected key exceeds the external sort buffer');
    if (this.charge + cost > this.budget) this.flush();
    if (!line || line.includes('\n')) throw Error('Invalid external sort record');
    const target = this.used + line.length * 2;
    if (target > this.arena.length) {
      const grown = Buffer.allocUnsafe(Math.min(this.budget, Math.max(2 * this.arena.length, target)));
      this.arena.copy(grown, 0, 0, this.used);
      this.arena = grown;
    }
    const n = this.arena.write(line, this.used, 'utf16le');
    if (n !== line.length * 2) throw Error('Incomplete external record');
    this.used += n;
    this.ends.push(this.used / 2);
    this.charge += cost;
  }

  create(writeRecords) {
    // create can nest when an outer producer drains the store. Its unfinished
    // bytes must survive inner flushes and intermediate merges.
    const buffer = Buffer.allocUnsafe(block);
    const path = join(this.dir, String(this.serial++));
    const hash = createHash('sha256');
    const fd = openSync(path, 'wx', 0o600);
    let length = 0, size = 0;
    const send = bytes => {
      for (let n = 0; n < bytes.length;) {
        const written = writeSync(fd, bytes, n, bytes.length - n);
        if (!written) throw Error('Short write to external sort run');
        n += written;
      }
      hash.update(bytes);
      size += bytes.length;
      this.stats.peakTempBytes = Math.max(this.stats.peakTempBytes, this.disk + size);
    };
    const flush = () => {
      if (length) send(buffer.subarray(0, length));
      length = 0;
    };
    try {
      writeRecords(line => {
        const size = Buffer.byteLength(line);
        if (length + size + 1 > block) flush();
        if (size >= block) send(Buffer.from(line));
        else length += buffer.write(line, length);
        buffer[length++] = 10;
      });
      flush();
    } finally { closeSync(fd); }
    this.disk += size;
    return {path, size, hash:hash.digest('hex')};
  }

  merge(runs, write) {
    const readers = [];
    try {
      for (const run of runs) readers.push(reader(run, this.budget));
      merge_disk_runs(readers.length, i => readers[i].next(), write);
    } finally {
      for (const input of readers) input.close();
    }
    if (runs.length > 1) this.stats.merges++;
  }

  discard(runs) {
    for (const run of runs) {
      unlinkSync(run.path);
      this.disk -= run.size;
    }
  }

  combine(runs) {
    const output = this.create(write => this.merge(runs, write));
    this.discard(runs);
    return output;
  }

  flush() {
    if (!this.charge) return;
    let run = this.create(write => {
      const records = this.arena.toString('utf16le', 0, this.used);
      const error = sort_disk_block(records, this.ends.length, i => this.ends[i], write);
      if (error) throw Error(error);
    });
    this.used = 0;
    this.ends.length = 0;
    this.charge = 0;
    this.stats.runs++;
    for (let level = 0;; level++) {
      const group = this.levels[level] ??= [];
      group.push(run);
      if (group.length < fanIn) return;
      run = this.combine(group);
      group.length = 0;
    }
  }

  finish(write) {
    this.flush();
    let runs = this.levels.flat();
    while (runs.length > fanIn) {
      const next = [];
      for (let i = 0; i < runs.length; i += fanIn) {
        const group = runs.slice(i, i + fanIn);
        next.push(group.length === 1 ? group[0] : this.combine(group));
      }
      runs = next;
    }
    this.merge(runs, write);
    this.discard(runs);
  }

  close() { rmSync(this.dir, {recursive:true, force:true}); }
}
