// The browser only chooses files and renders results. The compiled MoonBit
// bridge parses CSV, counts the selected text keys, and applies both thresholds.
{
  const demoFiles = @@COUNTS@@;
  const periods = ['old', 'new'];
  const labels = {old:'上期', new:'本期'};
  const files = {};
  const revision = {old:0, new:0};
  const key = get('counts-key');
  const second = get('counts-second');
  const showAll = get('counts-all');
  const status = get('counts-status');
  const table = get('counts-table');
  let sample = false;
  let columns = [];
  let latest;

  function clearResult() {
    latest = null;
    showAll.checked = false;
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
    if (ready && !key.value && columns.length === 1 && !second.value) key.value = columns[0];
    for (const input of [key, second]) suggestColumns(input);
    if (failures.length) status.textContent = '无法完成比较。' + failures.join(' ');
    else if (ready && !columns.length) status.textContent = '无法完成比较。两期表头中没有同名编号列。';
    else if (ready) {
      const missing = [key, second].find(input => input.value && !columns.includes(input.value));
      if (missing) status.textContent = missingColumnMessage(missing);
    }
  }

  function missingColumnMessage(input) {
    const action = input === second ? '请重新选择，或清空第二列改用单列。' : '请选择两期表头中都有的编号列。';
    return '无法完成比较。两期表头没有共同的「' + input.value + '」列。' + action;
  }

  // Bound the suggestions, but keep every shared column available by typing.
  function suggestColumns(input) {
    const other = input === key ? second : key;
    const names = columns.filter(name => name !== other.value && name.includes(input.value));
    options(input.list, names.slice(0, 100).map(name => [name, name]));
  }
  for (const input of [key, second]) {
    input.oninput = () => {
      clearResult();
      suggestColumns(input);
    };
    input.onfocus = () => suggestColumns(input);
  }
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
        key.value = second.value = '';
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
      const empty = [key.value, second.value].find(field =>
        field && error.message.endsWith('empty grouping column ' + field));
      const message = empty ? '业务编号为空，请补齐「' + empty + '」列后重新比较。' : error.message;
      throw Error(name + where + '：' + message);
    }
    file.grouping = {columns:groups, session};
    return session;
  }

  function renderChanges() {
    const report = latest.report;
    const all = showAll.checked;
    const total = all ? report.changes.length : report.alert_count;
    const limit = 20;
    const unit = all ? '项变化' : '个提醒';
    get('counts-detail').textContent = total > limit ?
      '下表展示前 ' + limit + ' ' + unit + '，共 ' + total + ' ' + unit + '。完整结果可下载。' : '';
    table.hidden = !total;
    const header = table.tHead.rows[0];
    header.replaceChildren();
    for (const label of [...report.group_by, '上期', '本期', all ? '增减' : '减少']) {
      const cell = document.createElement('th');
      cell.scope = 'col';
      cell.textContent = label;
      header.append(cell);
    }
    const body = table.tBodies[0];
    body.replaceChildren();
    for (const item of report.changes) {
      if (!all && !item.alert) continue;
      const row = body.insertRow();
      const delta = item.delta > 0 ? '+' + item.delta : item.delta;
      for (const value of [...item.key, item.old_count, item.new_count, all ? delta : -item.delta]) {
        row.insertCell().textContent = value;
      }
      if (body.rows.length === limit) break;
    }
  }

  showAll.onchange = renderChanges;

  function run() {
    clearResult();
    for (const input of [key, second]) {
      if (input.value && !columns.includes(input.value)) {
        status.textContent = missingColumnMessage(input);
        input.focus();
        return;
      }
    }
    if (key.value === second.value) {
      status.textContent = '请选择两个不同的列，或清空第二列改用单列。';
      second.focus();
      return;
    }
    try {
      const groups = JSON.stringify(second.value ? [key.value, second.value] : [key.value]);
      const [before, after] = periods.map(side => countSession(side, groups));
      const out = JSON.parse(compare_group_count_streams(before, after,
        get('counts-min').valueAsNumber, get('counts-percent').valueAsNumber));
      if (!out.complete) throw Error(out.message);
      const r = out.report;
      const unit = r.group_by.length === 2 ? '组合' : '编号';
      get('counts-result-title').textContent = r.alert_count ?
        r.alert_count + ' 个' + unit + '可能漏了记录' : '没有' + unit + '达到漏数提醒阈值';
      const fewer = r.changes.reduce((n, item) => n + Number(item.delta < 0), 0);
      const more = r.changes.length - fewer;
      const summary = '按 ' + r.group_by.join(' + ') + ' 比较：上期 ' + r.old_rows + ' 条，本期 ' + r.new_rows + ' 条。';
      get('counts-totals').textContent = summary + (r.changes.length ?
        '其中 ' + fewer + ' 组减少，' + more + ' 组增加。' : '各组条数相同。');
      get('counts-show-all').hidden = r.changes.length === r.alert_count;
      latest = out;
      renderChanges();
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
  function runDemo(data, name, primary, extra = '') {
    sample = true;
    for (const side of periods) {
      revision[side]++;
      files[side] = snapshot(name + ' · ' + labels[side], data[side]);
    }
    key.value = primary;
    second.value = extra;
    refreshFiles();
    get('counts-min').value = '1';
    get('counts-percent').value = '0';
    run();
  }
  get('counts-demo').onclick = () => runDemo(demoFiles.bus, '公交样例', 'trip_id');
  get('counts-store-demo').onclick = () => runDemo(demoFiles.stores, '门店样例', '商品', '门店');
}
