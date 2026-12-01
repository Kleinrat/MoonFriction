const cycleExample = @@CYCLES@@;
const fieldSchema = {...cycleExample.schema};
delete fieldSchema['x-moonfriction-rowRules'];

function checkCycles(schema, csv) {
  const session = open_csv_stream_dialect(JSON.stringify(schema), 'cycles.csv', '{}', 5);
  push_csv_chunk(session, csv);
  return JSON.parse(finish_csv_stream(session));
}

function showCycles(changed) {
  const csv = changed ? cycleExample.changed : cycleExample.original;
  const fields = checkCycles(fieldSchema, csv);
  const rules = checkCycles(cycleExample.schema, csv);
  get('cycles-raw').textContent = csv;
  get('cycles-line').textContent = csv.split('\n')[3];
  const verdict = report => report.ok ? report.rows + ' 条通过' : report.error_count + ' 条错误';
  get('cycles-fields').textContent = verdict(fields);
  get('cycles-rules').textContent = verdict(rules);
  get('cycles-diagnostic').textContent = rules.ok
    ? '全部记录的起点都早于终点。'
    : rules.errors.map(e => '文件第 ' + e.source.startLine + ' 行 · ' + e.code + ' · ' + e.message).join('\n');
  get('cycles-break').disabled = changed;
  get('cycles-restore').disabled = !changed;
}
get('cycles-break').onclick = () => showCycles(true);
get('cycles-restore').onclick = () => showCycles(false);
showCycles(false);
