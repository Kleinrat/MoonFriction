import {createReadStream} from 'node:fs';
import {readFile, realpath, stat} from 'node:fs/promises';
import path from 'node:path';
import {finishCsv, openCsv, pushCsv} from './validator.mjs';

// Escape workflow command data before it reaches the runner's command parser.
function commandData(value) {
  return String(value).replaceAll('%', '%25').replaceAll('\r', '%0D').replaceAll('\n', '%0A');
}

function property(value) {
  return commandData(value).replaceAll(':', '%3A').replaceAll(',', '%2C');
}

function annotate(name, error) {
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
  console.log('::error ' + attributes.join(',') + '::' + commandData(message));
}

function inside(workspace, filename) {
  const rel = path.relative(workspace, filename);
  return rel !== '..' && !rel.startsWith('..' + path.sep) && !path.isAbsolute(rel);
}

async function inputFile(workspace, key) {
  const supplied = process.env['INPUT_' + key.toUpperCase()];
  if (!supplied) {
    if (key === 'dialect') return null;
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

async function run() {
  const workspace = await realpath(process.env.GITHUB_WORKSPACE ?? process.cwd());
  const csv = await inputFile(workspace, 'csv');
  const schema = await inputFile(workspace, 'schema');
  const dialect = await inputFile(workspace, 'dialect');
  const session = openCsv(await readText(schema), csv.name, dialect ? await readText(dialect) : '{}', 10);
  if (!pushCsv(session, '')) {
    for (const error of JSON.parse(finishCsv(session)).errors) {
      annotate(error.field === 'dialect' && dialect ? dialect.name : schema.name, error);
    }
    return 2;
  }
  const decoder = new TextDecoder('utf-8', {fatal: true});
  try {
    for await (const bytes of createReadStream(csv.target)) {
      if (!pushCsv(session, decoder.decode(bytes, {stream: true}))) break;
    }
    if (pushCsv(session, '')) pushCsv(session, decoder.decode());
  } catch (error) {
    annotate(csv.name, {code: 'input', message: 'Cannot read CSV as UTF-8: ' + error.message});
    return 2;
  }
  const report = JSON.parse(finishCsv(session));
  for (const error of report.errors) annotate(csv.name, error);
  if (report.ok) {
    console.log('Validated ' + commandData(csv.name) + ': ' + report.rows +
      (report.rows === 1 ? ' data row.' : ' data rows.'));
    return 0;
  }
  const count = report.error_count ?? report.errors.length;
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
