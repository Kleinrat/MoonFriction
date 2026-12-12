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
  const diagKey = get('diagnosis-key');
  const diagSecond = get('diagnosis-second');
  const childKey = get('diagnosis-child-key');
  const childSecond = get('diagnosis-child-second');
  const reference = get('diagnosis-reference');
  const referenceSecond = get('diagnosis-reference-second');
  const withChild = get('diagnosis-with-child');
  const diagStatus = get('diagnosis-status');
  const childFiles = {};
  const childRevision = {old:0, new:0};
  let sample = false;
  let childSample = false;
  let columns = [];
  let childColumns = [];
  let latest;
  let latestDiagnosis;

  function clearResult() {
    latest = null;
    showAll.checked = false;
    get('counts-download').disabled = true;
    get('counts-result').hidden = true;
    table.tBodies[0].replaceChildren();
    status.textContent = '';
  }

  function snapshot(name, csv) {
    const handle = open_lookup_csv(name.replaceAll(': ', '：'), csv);
    const names = lookupColumns(handle);
    // lookup strips the file signature itself; stream sessions accept decoded text.
    return {name, handle, columns:names, csv:csv.startsWith('\uFEFF') ? csv.slice(1) : csv};
  }

  function clearDiagnosis() {
    latestDiagnosis = null;
    get('diagnosis-result').hidden = true;
    get('diagnosis-download').disabled = true;
    get('diagnosis-findings').replaceChildren();
    diagStatus.textContent = '';
    if (withChild.checked) showChildErrors();
  }

  function invalidateAll() {
    clearResult();
    clearDiagnosis();
  }

  function sharedColumns(entries) {
    const newNames = new Set(entries.new?.columns);
    return periods.every(side => entries[side]?.columns) ?
      entries.old.columns.filter(name => newNames.has(name)) : [];
  }

  function refreshFiles() {
    invalidateAll();
    const failures = [];
    for (const side of periods) {
      const entry = files[side];
      get('counts-' + side + '-name').textContent = entry?.name ?? '';
      if (entry?.error) failures.push(labels[side] + '「' + entry.name + '」' + entry.error);
    }
    const ready = periods.every(side => files[side]?.columns);
    columns = sharedColumns(files);
    get('counts-form').hidden = !columns.length;
    get('diagnosis-panel').hidden = !columns.length;
    if (ready && !key.value && columns.length === 1 && !second.value) key.value = columns[0];
    for (const input of [key, second]) suggestColumns(input);
    for (const input of [diagKey, diagSecond]) suggestDiagnosisColumns(input);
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
      invalidateAll();
      suggestColumns(input);
    };
    input.onfocus = () => suggestColumns(input);
  }
  for (const id of ['counts-min', 'counts-percent']) get(id).oninput = invalidateAll;

  for (const side of periods) {
    const widget = get('counts-' + side + '-file');
    get('counts-' + side + '-choose').onclick = () => widget.click();
    widget.onchange = async () => {
      const file = widget.files[0];
      widget.value = '';
      if (!file) return;
      if (sample) {
        for (const period of periods) { delete files[period]; revision[period]++; }
        sample = false;
        key.value = second.value = '';
        resetDiagnosisInputs();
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
  function loadDemo(data, name, primary, extra = '') {
    sample = true;
    resetDiagnosisInputs();
    for (const side of periods) {
      revision[side]++;
      files[side] = snapshot(name + ' · ' + labels[side], data[side]);
    }
    key.value = primary;
    second.value = extra;
    refreshFiles();
    get('counts-min').value = '1';
    get('counts-percent').value = '0';
  }
  function runDemo(data, name, primary, extra = '') {
    loadDemo(data, name, primary, extra);
    run();
  }
  get('counts-demo').onclick = () => runDemo(demoFiles.bus, '公交样例', 'trip_id');
  get('counts-store-demo').onclick = () => runDemo(demoFiles.stores, '门店样例', '商品', '门店');

  const identityPairs = [[diagKey, diagSecond], [childKey, childSecond], [reference, referenceSecond]];
  function suggestDiagnosisColumns(input) {
    const pair = identityPairs.find(p => p.includes(input));
    const other = pair.find(field => field !== input);
    const candidates = pair[0] === diagKey ? columns : childColumns;
    const names = candidates.filter(name => name !== other.value && name.includes(input.value));
    options(input.list, names.slice(0,100).map(name => [name,name]));
  }

  function updateChildControls() {
    get('diagnosis-child').hidden = !withChild.checked;
    get('diagnosis-reference-extra').hidden = !diagSecond.value;
    referenceSecond.disabled = !diagSecond.value;
  }

  function showChildErrors() {
    const failures = periods.flatMap(side => childFiles[side]?.error ?
      [labels[side] + '关联表「' + childFiles[side].name + '」' + childFiles[side].error] : []);
    if (failures.length) diagStatus.textContent = '无法完成诊断。' + failures.join(' ');
    else if (periods.every(side => childFiles[side]?.columns) && !childColumns.length)
      diagStatus.textContent = '无法完成诊断。两期关联表没有同名列。';
  }

  function refreshChildFiles() {
    childColumns = sharedColumns(childFiles);
    for (const side of periods) get('diagnosis-' + side + '-name').textContent = childFiles[side]?.name ?? '';
    for (const input of [childKey, childSecond, reference, referenceSecond]) suggestDiagnosisColumns(input);
    clearDiagnosis();
  }

  function resetChildInputs() {
    childSample = false;
    for (const side of periods) { delete childFiles[side]; childRevision[side]++; }
    childKey.value = childSecond.value = reference.value = referenceSecond.value = '';
    refreshChildFiles();
  }

  function resetDiagnosisInputs() {
    diagKey.value = diagSecond.value = '';
    withChild.checked = false;
    resetChildInputs();
    updateChildControls();
    get('diagnosis-details').open = false;
  }

  for (const pair of identityPairs) for (const input of pair) {
    input.oninput = () => {
      updateChildControls();
      clearDiagnosis();
      suggestDiagnosisColumns(input);
    };
    input.onfocus = () => suggestDiagnosisColumns(input);
  }
  withChild.onchange = () => { updateChildControls(); clearDiagnosis(); };

  for (const side of periods) {
    const widget = get('diagnosis-' + side + '-file');
    get('diagnosis-' + side + '-choose').onclick = () => widget.click();
    widget.onchange = async () => {
      const file = widget.files[0];
      widget.value = '';
      if (!file) return;
      if (childSample) resetChildInputs();
      const ticket = ++childRevision[side];
      childFiles[side] = {name:file.name};
      refreshChildFiles();
      try {
        const csv = await readSmallCsv(file);
        if (ticket !== childRevision[side]) return;
        childFiles[side] = snapshot(file.name, csv);
      } catch (error) {
        if (ticket !== childRevision[side]) return;
        childFiles[side] = {name:file.name, error:error instanceof DOMException ? '无法读取该文件，请重新选择。' : error.message};
      }
      refreshChildFiles();
    };
  }

  function checkedColumns(primary, extra, available, label, requireExtra = false) {
    if (!primary.value || (requireExtra && !extra?.value)) throw Error('请完整选择' + label + '。');
    const chosen = [primary.value, ...(extra?.value ? [extra.value] : [])];
    for (const name of chosen) if (!available.includes(name))
      throw Error(label + '「' + name + '」不在两期共同表头中，请重新选择。');
    if (new Set(chosen).size !== chosen.length) throw Error(label + '需要使用不同的列。');
    return chosen;
  }

  const missingReasons = {
    group_disappeared:'该分组本期消失，排查整组漏导或正常调整。',
    group_decreased:'该分组条数减少，排查漏导或正常删减。',
    count_offset:'该分组条数没有净减少，核对新增、移入或冲突行数变化是否抵消缺失。',
  };
  const referenceReasons = {
    target_removed:'原引用未变，但原有目标已缺失（本次缺失影响）',
    already_missing:'上期已缺失，本期仍缺失',
    reference_changed:'引用目标或状态变化，本期找不到目标',
    source_added:'本期新增的关联记录找不到目标',
    ambiguous_target:'存在重复目标，无法唯一确认引用',
    empty_reference:'本期引用编号为空',
    restored:'引用恢复为唯一匹配',
    source_removed:'上期引用有问题的关联记录，本期已不存在',
  };
  const referenceStates = {absent:'记录不存在', empty:'引用为空', missing:'目标未找到', ambiguous:'目标不唯一', matched:'唯一匹配'};
  const displayKey = tuple => tuple.map(text => '「' + JSON.stringify(text).slice(1,-1) + '」').join(' / ');
  const displayLine = span => span ? lineSpan(span) : '—';
  const displayMany = (entries, format) => entries.slice(0,20).map(format).join('、') +
    (entries.length > 20 ? '…（共 ' + entries.length + ' 项）' : '');
  function renderList(id, title, items, describe) {
    if (!items.length) return;
    const section = document.createElement('section');
    section.id = 'diagnosis-' + id;
    const heading = document.createElement('h3');
    heading.textContent = title + '（' + items.length + '）';
    section.append(heading);
    if (items.length) {
      const list = document.createElement('ul');
      for (const item of items.slice(0,20)) {
        const li = document.createElement('li');
        li.textContent = describe(item);
        list.append(li);
      }
      section.append(list);
    }
    if (items.length > 20) {
      const note = document.createElement('p');
      note.className = 'note';
      note.textContent = '仅展示前 20 项，下载 JSON 可查看全部 ' + items.length + ' 项。';
      section.append(note);
    }
    get('diagnosis-findings').append(section);
  }

  function describeConflict(item) {
    return displayKey(item.key) + ' · ' + (item.reason === 'empty_key' ? '编号为空' : '编号重复') +
      '；上期行号：' + (displayMany(item.old_lines, displayLine) || '—') +
      '；本期行号：' + (displayMany(item.new_lines, displayLine) || '—');
  }

  function renderDiagnosis(out) {
    const r = out.report;
    const counts = r.counts;
    const impact = r.impact;
    const affected = impact?.findings.filter(f => f.reason === 'target_removed') ?? [];
    const first = r.missing.find(item => item.affected_keys.length) ?? r.missing[0];
    const downstream = impact?.findings.filter(item => ['missing','ambiguous'].includes(item.new_status)) ?? [];
    let lead;
    if (first) {
      lead = '先核对上期第 ' + displayLine(first.old_lines) + ' 行的' + r.key_columns.join(' + ') +
        displayKey(first.key) + '，本期找不到这个编号。';
      if (first.affected_keys.length) lead += r.child_key_columns.join(' + ') +
        displayKey(first.affected_keys[0]) + ' 仍在引用它。';
      else if (first.reason === 'count_offset') lead += '该组总数未降，仍有旧编号消失。';
    } else if (r.conflicts.length || impact?.child_conflicts.length) {
      lead = '有些记录无法唯一配对。请先核对下方列出的空编号或重号。';
    } else if (downstream.length) {
      lead = '主表没有缺失编号。关联表中有 ' + downstream.length + ' 条引用无法唯一匹配，请核对关联记录。';
    } else if (r.moved.length) {
      lead = '没有编号消失。' + r.moved.length + ' 条记录换了分组，请核对分组字段是否按预期调整。';
    } else {
      lead = '本期保留了上期所有记录编号。' + (impact ? '没有发现缺失或重号目标。' : '');
    }
    get('diagnosis-lead').textContent = lead;
    get('diagnosis-totals').textContent = '按 ' + counts.group_by.join(' + ') + ' 分组：上期 ' + counts.old_rows +
      ' 条，本期 ' + counts.new_rows + ' 条，' + counts.alert_count + ' 组达到条数提醒阈值。按 ' + r.key_columns.join(' + ') + ' 定位具体记录。';
    for (const [id, value] of [['missing-count',r.missing.length], ['added-count',r.added.length],
        ['moved-count',r.moved.length], ['impact-count',impact ? affected.length : '未检查']]) get('diagnosis-' + id).textContent = value;
    get('diagnosis-caution').textContent = r.conflicts.length || impact?.child_conflicts.length ?
      '存在空编号或重号冲突，无法根据这些编号判断记录是否缺失、是否移动或受影响；先核对冲突。' :
      '只把两期稳定唯一编号的消失记为缺失；同一编号移组不算缺失。';
    renderList('missing', '本期缺失记录', r.missing, item => displayKey(item.key) + ' · 上期第 ' +
      displayLine(item.old_lines) + ' 行 · 分组 ' + displayKey(item.group) + '。' +
      (missingReasons[item.reason] ?? item.reason) + (impact ? ' 因这条记录缺失而失去匹配的编号：' +
        (displayMany(item.affected_keys, displayKey) || '无') + '。' : ''));
    renderList('added', '本期新增记录', r.added, item => displayKey(item.key) + ' · 本期第 ' +
      displayLine(item.new_lines) + ' 行 · 分组 ' + displayKey(item.group));
    renderList('moved', '同一编号移组', r.moved, item => displayKey(item.key) + ' · 上期第 ' +
      displayLine(item.old_lines) + ' 行 ' + displayKey(item.old_group) + ' → 本期第 ' +
      displayLine(item.new_lines) + ' 行 ' + displayKey(item.new_group));
    renderList('conflicts', '主表编号冲突（不推断配对）', r.conflicts, describeConflict);
    const alerts = new Set(counts.changes.filter(item => item.alert).map(item => JSON.stringify(item.key)));
    renderList('groups', '分组条数解释（包括等量替换）', r.balances, item => displayKey(item.group) + ' · 上期 ' + item.old_count +
      ' 条 → 本期 ' + item.new_count + ' 条；缺失 ' + item.missing + '，新增 ' + item.added +
      '，移出 ' + item.moved_out + '，移入 ' + item.moved_in + '；冲突行数上期 ' + item.conflict_old +
      '、本期 ' + item.conflict_new + (alerts.has(JSON.stringify(item.group)) ? ' · 达到提醒阈值' : ''));
    if (impact) {
      renderList('impact', '关联记录的变化与原因', impact.findings, item =>
        displayKey(item.key) + ' · ' + (referenceReasons[item.reason] ?? item.reason) + '。上期第 ' +
        displayLine(item.old_child_lines) + ' 行：' + (item.old_reference ? displayKey(item.old_reference) : '—') +
        '（' + referenceStates[item.old_status] + '） → 本期第 ' + displayLine(item.new_child_lines) +
        ' 行：' + (item.new_reference ? displayKey(item.new_reference) : '—') + '（' + referenceStates[item.new_status] + '）。');
      renderList('child-conflicts', '关联表编号冲突（不推断配对）', impact.child_conflicts, describeConflict);
    }
    latestDiagnosis = out;
    get('diagnosis-download').disabled = false;
    get('diagnosis-result').hidden = false;
    get('diagnosis-result-title').focus();
    get('diagnosis-result-title').scrollIntoView({block:'start'});
  }

  function runDiagnosis() {
    clearDiagnosis();
    if (diagStatus.textContent) return;
    try {
      const groups = checkedColumns(key, second, columns, '业务分组列');
      const keys = checkedColumns(diagKey, diagSecond, columns, '唯一记录编号列');
      const min = get('counts-min'), percent = get('counts-percent');
      if (!min.checkValidity() || !percent.checkValidity()) throw Error('请在上方输入有效的条数及降幅门槛。');
      const handles = periods.map(side => files[side].handle);
      let childKeys = [], references = [], childHandles = handles;
      if (withChild.checked) {
        if (!periods.every(side => childFiles[side]?.columns)) throw Error('请选择两期关联 CSV 后再诊断。');
        childKeys = checkedColumns(childKey, childSecond, childColumns, '关联记录编号列');
        references = checkedColumns(reference, keys.length === 2 ? referenceSecond : null,
          childColumns, '引用主表编号列', keys.length === 2);
        childHandles = periods.map(side => childFiles[side].handle);
      }
      const out = JSON.parse(diagnose_versions_json(...handles, ...childHandles,
        JSON.stringify({keys,groups,child_keys:childKeys,references,min_loss:min.valueAsNumber,min_percent:percent.valueAsNumber})));
      if (!out.complete) throw Error(out.message);
      renderDiagnosis(out);
    } catch (error) {
      clearDiagnosis();
      diagStatus.textContent = '无法完成诊断。' + error.message;
    }
  }

  get('diagnosis-form').onsubmit = event => { event.preventDefault(); runDiagnosis(); };
  get('diagnosis-download').onclick = () => {
    if (latestDiagnosis) download('moonfriction-diagnosis.json', 'application/json', JSON.stringify(latestDiagnosis,null,2) + '\n');
  };
  get('diagnosis-demo').onclick = () => {
    loadDemo(demoFiles.stores, '门店样例', '商品', '门店');
    diagKey.value = '流水号';
    childSample = true;
    for (const side of periods) {
      childRevision[side]++;
      childFiles[side] = snapshot('订单样例 · ' + labels[side], demoFiles.orders[side]);
    }
    withChild.checked = true;
    childKey.value = '订单号';
    reference.value = '流水号';
    refreshChildFiles();
    updateChildControls();
    runDiagnosis();
    if (!latestDiagnosis) get('diagnosis-details').open = true;
  };
}
