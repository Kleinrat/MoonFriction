// Host boundary only. MoonBit scans the CSV and classifies every assignment.
import {scanCsv} from './disk-csv.mjs';
import {start_code_audit, feed_code_audit, finish_code_audit}
  from '../_build/js/release/build/src/api/api.js';

export async function auditCodes(args) {
  const files = args.slice(0, 3);
  if (files.length !== 3 || files.some(f => !f || f.startsWith('--'))) {
    throw Error('Expected OLD.csv NEW.csv REFERENCES.csv before column options');
  }
  const options = new Map();
  const required = ['--code', '--owner', '--ref', '--expected'];
  for (let i = 3; i < args.length; i++) {
    const [flag, attached] = args[i].split(/=(.*)/s, 2);
    if (options.has(flag) || (!required.includes(flag) && flag !== '--max-examples')) {
      throw Error('Unknown or repeated option: ' + flag);
    }
    const value = attached ?? args[++i];
    if (!value || (attached === undefined && value.startsWith('--'))) throw Error('Missing value for ' + flag);
    options.set(flag, value);
  }
  for (const flag of required) if (!options.has(flag)) throw Error('Missing ' + flag);
  const [code, owner, ref, expected] = required.map(flag => options.get(flag));
  if (code === owner || ref === expected) throw Error('Select two different columns per file');
  const limit = options.get('--max-examples') ?? '5';
  if (!/^\d+$/.test(limit) || Number(limit) > 2147483647) throw Error('Invalid --max-examples');
  const audit = start_code_audit(Number(limit));
  for (const [stage, file] of files.entries()) {
    let positions;
    const columns = stage === 2 ? [ref, expected] : [code, owner];
    await scanCsv(file, {
      columns,
      onHeader(names) {
        positions = columns.map(name => {
          const index = names.indexOf(name);
          if (index < 0) throw Error('Unknown column: ' + name);
          return index;
        });
      },
      onRow(row, first, last) {
        const error = feed_code_audit(audit, stage, row[positions[0]], row[positions[1]], first, last);
        if (error) throw Error(error);
      },
    });
  }
  const report = JSON.parse(finish_code_audit(audit));
  if (!report.complete) throw Error(report.message);
  return {report, exitCode: report.ok ? 0 : 1};
}
