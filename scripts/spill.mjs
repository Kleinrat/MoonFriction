import {closeSync, mkdtempSync, openSync, readSync, rmSync, unlinkSync, writeSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {join} from 'node:path';
import {StringDecoder} from 'node:string_decoder';
import {new_disk_run, add_disk_line, flush_disk_run, merge_disk_runs} from '../_build/js/release/build/src/api/api.js';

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
    this.buffer = new_disk_run();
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
    add_disk_line(this.buffer, line);
    this.charge += cost;
  }

  create(writeRecords) {
    const path = join(this.dir, String(this.serial++));
    const fd = openSync(path, 'wx', 0o600);
    const hash = createHash('sha256');
    let parts = [], length = 0, size = 0;
    const flush = () => {
      if (!length) return;
      const bytes = Buffer.from(parts.join(''));
      for (let n = 0; n < bytes.length;) {
        const written = writeSync(fd, bytes, n, bytes.length - n);
        if (!written) throw Error('Short write to external sort run');
        n += written;
      }
      hash.update(bytes);
      size += bytes.length;
      this.stats.peakTempBytes = Math.max(this.stats.peakTempBytes, this.disk + size);
      parts = [];
      length = 0;
    };
    try {
      writeRecords(line => {
        parts.push(line, '\n');
        length += line.length + 1;
        if (length >= block) flush();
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
    let run = this.create(write => flush_disk_run(this.buffer, write));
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
