// The browser only chooses files and renders results. The compiled MoonBit
// bridge parses CSV, counts the selected text keys, and applies both thresholds.
{
  const demoFiles = @@COUNTS@@;
  const periods = ['old', 'new'];
  const labels = {old:'上期', new:'本期'};
  const files = {};
  const revision = {old:0, new:0};
  const key = get('counts-key');
  const status = get('counts-status');
  const table = get('counts-table');
  let sample = false;
  let columns = [];
  let latest;

  function clearResult() {
    latest = null;
    get('counts-download').disabled = true;
    get('counts-result').hidden = true;
    table.tBodies[0].replaceChildren();
    status.textContent = '';
  }

  function snapshot(name, csv) {
    const names = lookupColumns(open_lookup_csv('CSV', csv));
    // lookup strips the file signature itself; stream sessions accept decoded text.
    return {name, columns:names, csv:csv.startsWith('\uFEFF') ? csv.slice(1) : csv};
  }

  function refreshFiles() {
    clearResult();
    const failures = [];
    for (const side of periods) {
      const entry = files[side];
      get('counts-' + side + '-name').textContent = entry?.name ?? '';
      if (entry?.error) failures.push(labels[side] + '「' + entry.name + '」' + entry.error);
    }
    const ready = periods.every(side => files[side]?.columns);
    const newNames = new Set(files.new?.columns);
    columns = ready ? files.old.columns.filter(name => newNames.has(name)) : [];
    get('counts-form').hidden = !columns.length;
    options(get('counts-columns'), columns.slice(0, 100).map(name => [name,name]));
    if (ready && !columns.includes(key.value)) key.value = columns.length === 1 ? columns[0] : '';
    if (failures.length) status.textContent = '无法完成比较。' + failures.join(' ');
    else if (ready && !columns.length) status.textContent = '无法完成比较。两期表头中没有同名编号列。';
  }

  // Keep suggestions bounded even for very wide input; typed columns remain available.
  key.oninput = () => {
    clearResult();
    options(get('counts-columns'), columns.filter(name => name.includes(key.value)).slice(0, 100).map(name => [name,name]));
  };
  for (const id of ['counts-min', 'counts-percent']) get(id).oninput = clearResult;

  for (const side of periods) {
    const widget = get('counts-' + side + '-file');
    get('counts-' + side + '-choose').onclick = () => widget.click();
    widget.onchange = async () => {
      const file = widget.files[0];
      widget.value = '';
      if (!file) return;
      if (sample) {
        for (const period of periods) delete files[period];
        sample = false;
        key.value = '';
      }
      const ticket = ++revision[side];
      files[side] = {name:file.name};
      refreshFiles();
      try {
        const csv = await readSmallCsv(file);
        if (ticket !== revision[side]) return;
        files[side] = snapshot(file.name, csv);
      } catch (error) {
        if (ticket !== revision[side]) return;
        files[side] = {name:file.name, error:error instanceof DOMException ? '无法读取该文件，请重新选择。' : error.message};
      }
      refreshFiles();
    };
  }

  function countSession(side, groups) {
    const file = files[side];
    // Each selected file keeps at most one finished grouping, independent of thresholds.
    if (file.grouping?.columns === groups) return file.grouping.session;
    const name = labels[side] + '「' + file.name + '」';
    const session = open_group_count_csv(name, groups);
    push_csv_chunk(session, file.csv);
    const out = JSON.parse(finish_csv_stream(session));
    if (!out.complete) {
      const error = out.errors[0];
      const span = error.source;
      const where = span ? '第 ' + lineSpan([span.startLine, span.endLine]) + ' 行' : '';
      const message = error.message.endsWith('empty grouping column ' + key.value) ?
        '业务编号为空，请补齐后重新比较。' : error.message;
      throw Error(name + where + '：' + message);
    }
    file.grouping = {columns:groups, session};
    return session;
  }

  function run() {
    clearResult();
    if (!columns.includes(key.value)) {
      status.textContent = '无法完成比较。请选择两期表头中都有的编号列。';
      key.focus();
      return;
    }
    try {
      const groups = JSON.stringify([key.value]);
      const [before, after] = periods.map(side => countSession(side, groups));
      const out = JSON.parse(compare_group_count_streams(before, after,
        get('counts-min').valueAsNumber, get('counts-percent').valueAsNumber));
      if (!out.complete) throw Error(out.message);
      const r = out.report;
      get('counts-result-title').textContent = r.alert_count ? r.alert_count + ' 个编号可能漏了记录' : '没有编号达到漏数提醒阈值';
      get('counts-totals').textContent = '按 ' + key.value + ' 比较：上期 ' + r.old_rows + ' 条，本期 ' + r.new_rows + ' 条。';
      const limit = 20;
      get('counts-detail').textContent = r.alert_count > limit ? '下表展示前 ' + limit + ' 个提醒，共 ' + r.alert_count + ' 个。' : '';
      table.hidden = !r.alert_count;
      let shown = 0;
      for (const item of r.changes) {
        if (!item.alert) continue;
        const row = table.tBodies[0].insertRow();
        for (const value of [item.key[0],item.old_count,item.new_count,-item.delta]) row.insertCell().textContent = value;
        if (++shown === limit) break;
      }
      latest = out;
      get('counts-download').disabled = false;
      get('counts-result').hidden = false;
      get('counts-result-title').focus();
    } catch (error) {
      status.textContent = '无法完成比较。' + error.message;
    }
  }

  get('counts-download').onclick = () => {
    if (latest) download('moonfriction-group-counts.json', 'application/json', JSON.stringify(latest,null,2) + '\n');
  };
  get('counts-form').onsubmit = event => { event.preventDefault(); run(); };
  get('counts-demo').onclick = () => {
    sample = true;
    for (const side of periods) {
      revision[side]++;
      files[side] = snapshot('公交样例 · ' + labels[side], demoFiles[side]);
    }
    refreshFiles();
    key.value = 'trip_id';
    get('counts-min').value = '1';
    get('counts-percent').value = '0';
    run();
  };
}
