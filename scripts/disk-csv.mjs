// Common host boundary for the disk-backed trace, delivery and history commands.
// CSV state (including quoted CRLF and physical line spans) lives in MoonBit.
import {createHash} from 'node:crypto';
import {open, stat} from 'node:fs/promises';
import {statSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {open_record_scan, open_projected_scan, push_csv_chunk, finish_csv_stream}
  from '../_build/js/release/build/src/api/api.js';

export function diskOptions(argv) {
  const args = [], seen = new Set();
  let memoryMiB = 4, tempDir = tmpdir();
  for (let i = 0; i < argv.length; i++) {
    const [option, attached] = argv[i].split(/=(.*)/s, 2);
    if (!['--external','--memory-mib','--temp-dir'].includes(option)) {
      args.push(argv[i]);
      continue;
    }
    if (seen.has(option)) throw Error('Repeated option: ' + option);
    seen.add(option);
    if (option === '--external') {
      if (attached !== undefined) throw Error('Unexpected value for --external');
      continue;
    }
    const value = attached ?? argv[++i];
    if (!value || (attached === undefined && value.startsWith('--'))) throw Error('Missing value for ' + option);
    if (option === '--memory-mib') {
      if (!/^[1-9]\d{0,2}$/.test(value) || Number(value) > 256) throw Error('Expected --memory-mib 1 to 256');
      memoryMiB = Number(value);
    } else {
      if (!statSync(value).isDirectory()) throw Error('Expected a temporary directory: ' + value);
      tempDir = value;
    }
  }
  return {args, memoryMiB, tempDir};
}

export async function scanCsv(file, {onHeader, onRow, columns, memoryMiB = 4}) {
  if (!Number.isInteger(memoryMiB) || memoryMiB < 1 || memoryMiB > 256) throw Error('Invalid CSV buffer size');
  if (!(await stat(file)).isFile()) throw Error('Expected a regular CSV file: ' + file);
  const handle = await open(file, 'r');
  try {
    const before = await handle.stat({bigint:true});
    if (!before.isFile()) throw Error('Expected a regular file');
    const hash = createHash('sha256'), decoder = new TextDecoder('utf-8', {fatal:true});
    const parser = columns
      ? open_projected_scan(String(file), memoryMiB * 65536, columns, onHeader, onRow)
      : open_record_scan(String(file), memoryMiB * 65536, onHeader, onRow);
    let bytes = 0, accepted = true;
    const buffer = Buffer.allocUnsafe(Math.min(128 * 1024, memoryMiB * 65536));
    for (;;) {
      const {bytesRead} = await handle.read(buffer, 0, buffer.length);
      if (!bytesRead) break;
      const chunk = buffer.subarray(0, bytesRead);
      bytes += bytesRead;
      hash.update(chunk);
      if (!push_csv_chunk(parser, decoder.decode(chunk, {stream:true}))) { accepted = false; break; }
    }
    if (accepted) push_csv_chunk(parser, decoder.decode());
    const result = JSON.parse(finish_csv_stream(parser));
    if (!result.complete) throw Error(JSON.stringify(result.errors));
    const after = await handle.stat({bigint:true});
    if (before.size !== BigInt(bytes) || before.size !== after.size || before.mtimeNs !== after.mtimeNs ||
        before.ctimeNs !== after.ctimeNs) throw Error('Source changed during CSV scan');
    return {rows:result.rows, bytes, sha256:hash.digest('hex')};
  } catch (e) {
    throw Error(file + ': ' + e.message, {cause:e});
  } finally {
    await handle.close();
  }
}
