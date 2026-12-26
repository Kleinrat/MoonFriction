import {createReadStream} from 'node:fs';
import {appendFile, mkdtemp, readFile, realpath, stat, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {finishCsv, openCsv, pushCsv, openReview, reviewDelta} from './validator.mjs';

// Escape workflow command data before it reaches the runner's command parser.
function commandData(value) {
  return String(value).replaceAll('%', '%25').replaceAll('\r', '%0D').replaceAll('\n', '%0A');
}

function property(value) {
  return commandData(value).replaceAll(':', '%3A').replaceAll(',', '%2C');
}

function annotate(name, error, severity = 'error') {
  const first = error.source?.startLine;
  const last = error.source?.endLine;
  const where = first ? name + ':' + first + (last > first ? '–' + last : '') : name;
  const context = [error.row > 0 && 'data row ' + error.row,
    error.field && 'field ' + error.field].filter(Boolean).join(', ');
  const attributes = ['title=' + property('MoonFriction / ' + error.code)];
  if (name) attributes.push('file=' + property(name));
  if (first) attributes.push('line=' + first, 'endLine=' + (last ?? first));
  const location = where + (context ? ' (' + context + ')' : '');
  const message = (location ? location + ': ' : '') + error.message;
  console.log('::' + severity + ' ' + attributes.join(',') + '::' + commandData(message));
}

function inside(workspace, filename) {
  const rel = path.relative(workspace, filename);
  return rel !== '..' && !rel.startsWith('..' + path.sep) && !path.isAbsolute(rel);
}

async function inputFile(workspace, key) {
  const supplied = process.env['INPUT_' + key.toUpperCase()];
  if (!supplied) {
    if (key === 'dialect' || key === 'baseline') return null;
    throw Error('Missing required input "' + key + '".');
  }
  const filename = path.resolve(workspace, supplied);
  if (path.isAbsolute(supplied) || !inside(workspace, filename)) {
    throw Error('The "' + key + '" input must name a file inside the checkout: ' + supplied);
  }
  const name = path.relative(workspace, filename).split(path.sep).join('/');
  try {
    const target = await realpath(filename);
    if (!inside(workspace, target)) throw Error('symlink resolves outside the checkout');
    if (!(await stat(target)).isFile()) throw Error('expected a regular file');
    return {name, target};
  } catch (error) {
    throw Error('Cannot open ' + key + ' file ' + name + ' (' + (error.code ?? error.message) + ').');
  }
}

async function readText(file) {
  try {
    const decoder = new TextDecoder('utf-8', {fatal: true});
    return decoder.decode(await readFile(file.target));
  } catch (error) {
    throw Error('Cannot read ' + file.name + ' as UTF-8: ' + error.message);
  }
}

async function scan(csv, session, schema, dialect) {
  if (!pushCsv(session, '')) {
    for (const error of JSON.parse(finishCsv(session)).errors) {
      annotate(error.field === 'dialect' && dialect ? dialect.name : schema.name, error);
    }
    return null;
  }
  const decoder = new TextDecoder('utf-8', {fatal: true});
  try {
    for await (const bytes of createReadStream(csv.target)) {
      if (!pushCsv(session, decoder.decode(bytes, {stream: true}))) break;
    }
    if (pushCsv(session, '')) pushCsv(session, decoder.decode());
  } catch (error) {
    annotate(csv.name, {code: 'input', message: 'Cannot read CSV as UTF-8: ' + error.message});
    return null;
  }
  return JSON.parse(finishCsv(session));
}

// Only numbers and a runner-created path enter command files. An annotation
// can contain details. The uploadable JSON deliberately omits cell values.
async function publish(report, counts) {
  const {GITHUB_OUTPUT, GITHUB_STEP_SUMMARY, RUNNER_TEMP} = process.env;
  const line = Object.entries(counts).map(([key,n]) => key + '=' + n).join('  ');
  if (GITHUB_STEP_SUMMARY) {
    await appendFile(GITHUB_STEP_SUMMARY, '### MoonFriction CSV\n\n' + line + '\n\n');
  }
  if (GITHUB_OUTPUT) {
    const outputs = {...counts};
    if (RUNNER_TEMP) {
      if (/[\r\n]/.test(RUNNER_TEMP) || !path.isAbsolute(RUNNER_TEMP)) throw Error('Invalid runner directory');
      const dir = await mkdtemp(path.join(RUNNER_TEMP, 'moonfriction-'));
      outputs.report = path.join(dir, 'audit.json');
      await writeFile(outputs.report, JSON.stringify(report, null, 2) + '\n', {flag:'wx',mode:0o600});
    }
    await appendFile(GITHUB_OUTPUT, Object.entries(outputs).map(([key,n]) => key + '=' + n + '\n').join(''));
  }
}

async function run() {
  const workspace = await realpath(process.env.GITHUB_WORKSPACE ?? process.cwd());
  const csv = await inputFile(workspace, 'csv');
  const schema = await inputFile(workspace, 'schema');
  const dialect = await inputFile(workspace, 'dialect');
  const previous = await inputFile(workspace, 'baseline');
  const mode = process.env['INPUT_FAIL-ON'] ?? 'any';
  if (!['new','any'].includes(mode) || (mode === 'new' && !previous)) {
    throw Error('Expected fail-on any, or new with a baseline CSV.');
  }
  const rules = await readText(schema);
  const settings = dialect ? await readText(dialect) : '{}';
  if (previous) {
    const a = await stat(previous.target, {bigint:true});
    const b = await stat(csv.target, {bigint:true});
    if (previous.target === csv.target || (a.ino !== 0n && a.dev === b.dev && a.ino === b.ino)) {
      throw Error('Baseline and current CSV must be different files.');
    }
    const old = openReview(rules, previous.name, settings);
    const current = openReview(rules, csv.name, settings);
    for (const [file, session] of [[previous,old],[csv,current]]) {
      const report = await scan(file,session,schema,dialect);
      if (!report) return 2;
      if (!report.complete) {
        for (const error of report.errors) annotate(file.name,error);
        return 2;
      }
    }
    const delta = JSON.parse(reviewDelta(old,current));
    if (!delta.complete) throw Error(delta.message);
    const counts = {errors:delta.after, introduced:delta.introduced.length,
      persistent:delta.persistent.length, absent:delta.absent.length};
    const passed = mode === 'new' ? delta.introduced.length === 0 : delta.after === 0;
    await publish({...delta,ok:passed,policy:mode,baseline:previous.name,csv:csv.name},counts);
    for (const e of delta.introduced.slice(0,10)) {
      annotate(csv.name,{...e,message:'New ' + e.code + ' finding.'});
    }
    for (const e of delta.persistent.slice(0,Math.max(0,10-counts.introduced))) {
      annotate(csv.name,{...e,message:'Existing ' + e.code + ' finding.'},mode === 'new' ? 'warning' : 'error');
    }
    console.log('Introduced ' + counts.introduced + ', persistent ' + counts.persistent +
      ', no longer observed ' + counts.absent + '. Policy ' + mode + '.');
    return passed ? 0 : 1;
  }
  const report = await scan(csv,openCsv(rules, csv.name, settings, 10),schema,dialect);
  if (!report) return 2;
  for (const error of report.errors) annotate(csv.name, error);
  const count = report.error_count ?? report.errors.length;
  if (report.complete) {
    await publish({...report, errors:report.errors.map(({code,row,field,source}) => ({code,row,field,source})),
      csv:csv.name,truncated:count > report.errors.length}, {errors:count});
  }
  if (report.ok) {
    console.log('Validated ' + commandData(csv.name) + ': ' + report.rows +
      (report.rows === 1 ? ' data row.' : ' data rows.'));
    return 0;
  }
  const total = count + (count === 1 ? ' validation error in ' : ' validation errors in ');
  const limit = count > report.errors.length ? ' Showing the first ' + report.errors.length + '.' : '';
  console.log(total + commandData(csv.name) + '.' + limit);
  return 1;
}

try {
  process.exitCode = await run();
} catch (error) {
  annotate('', {code: 'configuration', message: error.message});
  process.exitCode = 2;
}
