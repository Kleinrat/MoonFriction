// Exercise the exact browser files on each native CI host, even after export/reopen.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {runInThisContext} from 'node:vm';
const dir = new URL('../../third_party/sql.js/', import.meta.url);
const js = readFileSync(new URL('sql-wasm.js', dir), 'utf8');
const wasmBinary = readFileSync(new URL('sql-wasm.wasm', dir));
const init = runInThisContext('(function(require,__dirname){' + js + '\nreturn initSqlJs;})');
const SQL = await init(createRequire(import.meta.url), fileURLToPath(dir))({wasmBinary});
const db = new SQL.Database();
try {
  db.run('CREATE TABLE items (k TEXT PRIMARY KEY, n INTEGER)');
  const insert = db.prepare('INSERT INTO items VALUES (?,?)');
  try {
    for (const row of [['中文', 2], ['🌍', 3]]) insert.run(row);
  } finally {
    insert.free();
  }
  for (const pass of ['opened', 'reopened']) {
    if (pass === 'reopened') assert.ok(db.export().length);
    const rows = sql => db.exec(sql)[0].values;
    assert.deepEqual(rows('SELECT sqlite_version()'), [['3.49.1']]);
    assert.deepEqual(rows(`WITH b AS (SELECT '中文' AS k)
      SELECT a.k, COUNT(*), SUM(n) FROM items a LEFT JOIN b USING(k)
      WHERE b.k IS NULL GROUP BY a.k HAVING SUM(n) > 2`), [['🌍',1,3]]);
    const names = new Set(rows('PRAGMA function_list').map(r => r[0]));
    for (const name of ['median','mode','variance','stdev','lower_quartile','upper_quartile']) {
      assert.ok(!names.has(name), name);
      assert.throws(() => db.exec('SELECT ' + name + '(n) FROM items'), /no such function/);
    }
    console.log(pass, 'SQLite 3.49.1 queries verified, legacy functions absent');
  }
} finally {
  db.close();
}
