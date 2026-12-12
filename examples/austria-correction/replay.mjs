// Both engines read the complete CSVs. Only the byte decoding and column names are shared.
const columns = ['date', 'home_team', 'away_team', 'home_score', 'away_score', 'tournament', 'city', 'country', 'neutral'];
const group = ['country', 'city'];
const key = ['date', 'home_team', 'away_team'];
export const snapshots = [
  {name:'before', commit:'3b7588c3890b28942c9bb96a422024d0ff0cf14d', sha256:'6606b64c578f28ef9021e015f22f95d208ca6bd1ed8188e67800a66f779d379e'},
  {name:'after', commit:'dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65', sha256:'55bd5baad48e5a96e873f82ce1a89f791bc4687d6dab2991ef2b9c3bd3851a75'}
];

function check(ok, message) {
  if (!ok) throw new Error(message);
}
function equal(actual, expected, label) {
  check(JSON.stringify(actual) === JSON.stringify(expected), label + '核对失败');
}
function ordered(rows) {
  return rows.map(row => JSON.stringify(row)).sort();
}
function report(json) {
  const result = JSON.parse(json);
  check(result.complete && result.report, 'MoonFriction 未能完成比较');
  return result.report;
}
export async function decodeSnapshot(compressed, spec) {
  const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip'));
  const bytes = await new Response(stream).arrayBuffer();
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  equal(digest, spec.sha256, spec.name + ' 原始文件 SHA-256 ');
  return new TextDecoder('utf-8', {fatal:true}).decode(bytes);
}
function loadTable(db, parser, table, text) {
  const csv = parser.parse(text, {delimiter:',', skipEmptyLines:true});
  check(!csv.errors.length, '独立 CSV 解析失败');
  equal(csv.data.shift(), columns, '表头');
  // Only these pinned snapshots are known to have one physical line per row.
  // Guard that invariant before comparing SQLite rowid + the header with CSV spans.
  check(text.trimEnd().split(/\r\n|\r|\n/).length === csv.data.length + 1, '原档有空行或跨行记录');
  db.run(`CREATE TABLE ${table} (${columns.map(c => c + ' TEXT NOT NULL').join(',')})`);
  db.run('BEGIN');
  const insert = db.prepare(`INSERT INTO ${table} VALUES (${columns.map(() => '?')})`);
  try {
    for (const row of csv.data) {
      check(row.length === columns.length, '独立解析的字段数异常');
      insert.run(row);
    }
    db.run('COMMIT');
  } finally { insert.free(); }
}
function sqlRows(db, query) {
  return db.exec(query)[0]?.values ?? [];
}

export function replay(mf, SQL, parser, texts) {
  const db = new SQL.Database();
  try {
    const sessions = texts.map((text, i) => {
      const session = mf.open_group_count_csv(snapshots[i].name, JSON.stringify(group));
      mf.push_csv_chunk(session, text);
      check(JSON.parse(mf.finish_csv_stream(session)).complete, 'MoonFriction 读取 CSV 失败');
      loadTable(db, parser, i === 0 ? 'prior' : 'fixed', text);
      return session;
    });
    const count = (a,b) => report(mf.compare_group_count_streams(sessions[a], sessions[b], 1, 0));
    const forward = count(0,1), backward = count(1,0), control = count(1,1);
    const venues = sqlRows(db, `WITH tally AS (
      SELECT country,city,1 AS old_n,0 AS new_n FROM prior UNION ALL
      SELECT country,city,0,1 FROM fixed)
      SELECT country,city,SUM(old_n),SUM(new_n) FROM tally GROUP BY country,city`);
    const changed = venues.filter(row => row[2] !== row[3]);
    const deltas = r => ordered(r.changes.map(c => [...c.key,c.old_count,c.new_count,c.delta,c.alert]));
    equal(deltas(forward), ordered(changed.map(([c,v,a,b]) => [c,v,a,b,b-a,b<a])), '时间正序分组');
    equal(deltas(backward), ordered(changed.map(([c,v,a,b]) => [c,v,b,a,a-b,a<b])), '更正基准分组');
    const totals = sqlRows(db,'SELECT (SELECT COUNT(*) FROM prior),(SELECT COUNT(*) FROM fixed)')[0];
    equal([forward.old_rows,forward.new_rows], totals, '文件总数');
    equal([forward.old_groups,forward.new_groups,forward.unchanged_groups],
      [venues.filter(r=>r[2]>0).length,venues.filter(r=>r[3]>0).length,venues.length-changed.length], '地点组数');
    equal([forward.alert_count,backward.alert_count,control.alert_count,control.changes.length], [0,4,0,0], '提醒与对照');

    const handles = texts.map((text,i) => mf.open_lookup_csv(snapshots[i].name,text));
    const diff = report(mf.compare_versions_json(...handles,JSON.stringify(key)));
    // Count full row occurrences, so duplicates cannot disappear inside an SQL EXCEPT.
    const fields = columns.join(',');
    const rowDeltas = sqlRows(db, `WITH occurrences AS (
      SELECT ${fields},-1 AS n FROM prior UNION ALL SELECT ${fields},1 FROM fixed)
      SELECT ${fields}, SUM(n) FROM occurrences GROUP BY ${fields} HAVING SUM(n) <> 0`);
    check(rowDeltas.every(row => row[columns.length] === 1), '存在删除、替换或多重记录变化');
    equal(ordered(diff.added.map(r => columns.map(c => r.values[c]))),
      ordered(rowDeltas.map(r => r.slice(0,-1))), '所有补回记录的九个字段');
    const duplicateKeys = table => ordered(sqlRows(db, `SELECT ${key} FROM ${table} GROUP BY ${key} HAVING COUNT(*)>1`));
    equal(ordered(diff.conflicts.map(c => c.key)), duplicateKeys('prior'), '原版重复业务键');
    equal(duplicateKeys('fixed'), duplicateKeys('prior'), '更正版重复业务键');
    equal([diff.added.length,diff.removed.length,diff.changed.length,diff.conflicts.length], [11,0,0,2], '上游更正范围');
    check(diff.added.every(({values:r}) => r.home_team === 'Austria' || r.away_team === 'Austria'), '补回范围与上游说明不符');
    // Reverse direction deliberately: use the corrected file as a known reference.
    const diagnosis = report(mf.diagnose_versions_json(handles[1], handles[0], handles[1], handles[0],
      JSON.stringify({keys:key, groups:group, child_keys:[], references:[], min_loss:1, min_percent:0})));
    db.run('CREATE INDEX game_key ON prior(date,home_team,away_team)');
    const absent = sqlRows(db, `SELECT f.date,f.home_team,f.away_team,f.country,f.city,f.rowid+1
      FROM fixed f WHERE NOT EXISTS (SELECT 1 FROM prior p
      WHERE p.date=f.date AND p.home_team=f.home_team AND p.away_team=f.away_team)`);
    equal(ordered(diagnosis.missing.map(r => [...r.key,...r.group,...r.old_lines])),
      ordered(absent.map(row => [...row,row[5]])), '逐场定位与原始行号');
    equal([diagnosis.missing.length, diagnosis.added.length, diagnosis.moved.length,
      diagnosis.conflicts.length, diagnosis.counts.alert_count], [11,0,0,2,4], '反向诊断范围');
    equal(ordered(diagnosis.balances.filter(b => b.missing).map(b => [...b.group,b.missing])),
      ordered(changed.map(([c,v,a,b]) => [c,v,b-a])), '各地点缺失明细');
    return {totals, venues:venues.length, groups:forward.changes, games:diff.added,
      diagnosisAgainstCorrected:diagnosis,
      conflicts:diff.conflicts, alerts:[forward.alert_count,backward.alert_count,control.alert_count],
      sqlite:sqlRows(db,'SELECT sqlite_version()')[0][0], snapshots};
  } finally { db.close(); }
}
