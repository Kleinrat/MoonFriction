const auditDemo = @@AUDIT@@;
const ledger = {master:null, detail:null};
const readFailures = {master:null, detail:null};
const revisions = {master:0, detail:0};
let latestAudit;
const chosenPrimary = {master:null, detail:null};
const preview = {master:null, detail:null};
const keyColumns = side => [get(side + '-key').value, ...(get('lookup-composite').checked ? [get(side + '-extra').value] : [])];
const sides = ['master', 'detail'];
const tableLabels = {master:'台账', detail:'明细'};

function selectMode(focus = false) {
  const modes = [
    ['#rules-view', 'single-pane', 'mode-rules', null],
    ['#reconcile', 'lookup-pane', 'mode-lookup', 'lookup-title'],
    ['#row-rules', 'cycles-pane', 'mode-cycles', 'cycles-title'],
    ['#counts', 'counts-pane', 'mode-counts', 'counts-title'],
  ];
  const current = modes.find(mode => mode[0] === location.hash) || modes[0];
  for (const mode of modes) {
    get(mode[1]).hidden = mode !== current;
    if (mode === current) get(mode[2]).setAttribute('aria-current', 'page');
    else get(mode[2]).removeAttribute('aria-current');
  }
  if (focus && current[3]) get(current[3]).focus();
}
window.addEventListener('hashchange', () => selectMode(true));
selectMode();

function clearAudit() {
  latestAudit = null;
  get('lookup-result').hidden = true;
  get('lookup-status').textContent = sides.flatMap(side => {
    const failure = readFailures[side];
    return failure ? [tableLabels[side] + '读取失败（' + failure.name + '）。' + failure.reason] : [];
  }).join(' ');
}

function refreshPreview() {
  clearAudit();
  if (!ledger.master || !ledger.detail) return;
  for (const side of sides) {
    const keys = keyColumns(side);
    const result = JSON.parse(lookup_preview_json(ledger[side].handle, JSON.stringify(keys)));
    preview[side] = result.ok ? result.preview : null;
    const examples = preview[side]?.examples.map(tuple => tuple.map(value => {
      const shown = value.length > 48 ? value.slice(0,48) + '…' : value;
      return JSON.stringify(shown);
    }).join(' + '));
    get(side + '-preview').textContent = tableLabels[side] + ' · ' + keys.join(' + ') + '　' +
      (examples?.length ? examples.join('，') : (result.ok ? '只有表头' : '组合编号需要选择不同的列'));
  }
  const counts = '台账 ' + (preview.master?.whitespace_rows ?? 0) + ' 条、明细 ' + (preview.detail?.whitespace_rows ?? 0) + ' 条编号含首尾空白。';
  get('lookup-policy').textContent = counts + (get('lookup-trim').checked ? '将忽略首尾空白，保留前导零和大小写。' : '按原文匹配，保留前导零和大小写。');
}

function matchingColumn(columns, name) {
  if (!name) return null;
  if (columns.includes(name)) return name;
  // A unique name stem can pair 设备编号 with 设备号. Never guess among tied columns.
  const stem = v => v.trim().replace(/(?:编号|编码|号码|号)$/u, '');
  const matches = columns.filter(c => stem(c) && stem(c) === stem(name));
  return matches.length === 1 ? matches[0] : null;
}

function refreshFiles() {
  clearAudit();
  for (const side of sides) {
    const file = ledger[side] ?? readFailures[side];
    const state = readFailures[side] ? '（读取失败）' : '';
    get(side + '-name').textContent = file ? tableLabels[side] + ' · ' + file.name + state : '';
  }
  get('lookup-form').hidden = !ledger.master || !ledger.detail;
  const check = get('lookup-composite');
  const singleColumn = sides.some(s => ledger[s] && ledger[s].columns.length < 2);
  check.disabled = singleColumn || sides.some(s => !ledger[s]);
  if (singleColumn) check.checked = false;
  get('lookup-extra').hidden = !check.checked;
  refreshPreview();
}

function lookupColumns(handle) {
  const parsed = JSON.parse(lookup_columns_json(handle));
  if (!parsed.ok) {
    const message = parsed.message.split(': ').slice(1).join(': ');
    const errors = {
      'missing CSV header':'CSV 缺少表头，请在第一行填写列名。',
      'empty or repeated column name':'请为每一列填写不同的列名。',
      'Unterminated quoted field':'有一处引号没有闭合，请检查跨行内容。',
      'Quote inside an unquoted field':'字段内的引号格式有误，请用成对双引号包住该字段。',
      'Unexpected character after closing quote':'结束引号后仍有字符，请检查分隔符。'
    };
    const width = message.match(/^CSV line (\d+) has an unexpected number of columns$/);
    throw Error(width ? 'CSV 第 ' + width[1] + ' 行的列数与表头不一致。' : (errors[message] ?? '请检查 CSV 的表头、引号和每行的列数。'));
  }
  return parsed.columns;
}

function setLookupFile(side, name, csv) {
  const handle = open_lookup_csv(tableLabels[side], csv);
  const columns = lookupColumns(handle);
  const other = side === 'master' ? 'detail' : 'master';
  const previousKey = chosenPrimary[side] ?? get(side + '-key').value;
  const previousExtra = get(side + '-extra').value;
  const preferred = columns.includes(previousKey) ? previousKey : matchingColumn(columns, get(other + '-key').value);
  for (const suffix of ['-key','-extra']) options(get(side + suffix), columns.map(c => [c,c]));
  const key = get(side + '-key');
  if (columns.includes(preferred)) key.value = preferred;
  const second = columns.includes(previousExtra) && previousExtra !== key.value ? previousExtra : columns.find(c => c !== key.value);
  if (second !== undefined) get(side + '-extra').value = second;
  ledger[side] = {name, handle, columns};
  if (side === 'master' && ledger.detail && !chosenPrimary.detail) {
    const suggested = matchingColumn(ledger.detail.columns, key.value);
    if (suggested && suggested !== get('detail-key').value) {
      get('detail-key').value = suggested;
      const extra = get('detail-extra');
      if (extra.value === suggested && ledger.detail.columns.length > 1)
        extra.value = ledger.detail.columns.find(c => c !== suggested);
    }
  }
  if (!columns.includes(chosenPrimary[side])) chosenPrimary[side] = null;
  refreshFiles();
}

async function readSmallCsv(file) {
  if (!file.size) throw Error('CSV 是空的，请保留表头后重试。');
  if (file.size > 1024 * 1024) throw Error('文件超过 1 MiB。');
  const bytes = await file.arrayBuffer();
  let csv;
  try { csv = new TextDecoder('utf-8', {fatal:true,ignoreBOM:true}).decode(bytes); }
  catch { throw Error('请另存为 UTF-8 CSV。'); }
  if (!csv.trim()) throw Error('CSV 是空的，请保留表头后重试。');
  return csv;
}

for (const side of sides) {
  get(side + '-choose').onclick = () => get(side + '-file').click();
  get(side + '-file').onchange = async event => {
    const input = event.currentTarget;
    const file = input.files[0];
    input.value = '';
    if (!file) return;
    // A reload drops the CSV handles, but can restore checkbox values.
    // Forget stale match policies only on the first file of a new session.
    if (sides.every(s => revisions[s] === 0)) {
      get('lookup-composite').checked = false;
      get('lookup-trim').checked = false;
    }
    const revision = ++revisions[side];
    ledger[side] = null;
    readFailures[side] = null;
    refreshFiles();
    try {
      const csv = await readSmallCsv(file);
      if (revision !== revisions[side]) return;
      setLookupFile(side, file.name, csv);
    } catch (error) {
      if (revision !== revisions[side]) return;
      readFailures[side] = {name:file.name, reason:error instanceof DOMException ? '无法读取该文件，请重新选择。' : error.message};
      refreshFiles();
    }
  };
  get(side + '-key').onchange = () => { chosenPrimary[side] = get(side + '-key').value; refreshPreview(); };
  get(side + '-extra').onchange = refreshPreview;
}
get('lookup-trim').onchange = refreshPreview;
get('lookup-keep').onclick = () => {
  get('lookup-warning').hidden = true;
  get('lookup-result-title').focus();
};
get('lookup-remap').onclick = () => get('detail-key').focus();
get('lookup-composite').onchange = () => { refreshFiles(); };

const findingLabels = [
  ['missing_reference','明细找不到编号','查台账是否漏登记，或核对明细编号。','明细'],
  ['ambiguous_reference','明细对应多条台账记录','先核对列出的两条台账记录，再决定应保留哪个编号。','明细'],
  ['empty_reference','明细漏填编号','补齐编号后重新对账。','明细'],
  ['duplicate_master','台账重复登记','核对这次登记与首次登记的位置。','台账'],
  ['empty_master','台账漏填编号','补齐台账编号，明细才能引用它。','台账'],
  ['unused_master_keys','尚无明细引用的台账编号','这可能是尚未借出的设备，可按业务需要确认。','台账'],
];

function showAudit() {
  clearAudit();
  const masterKeys = keyColumns('master'), detailKeys = keyColumns('detail');
  if (sides.some(side => !preview[side])) {
    get('lookup-status').textContent = '组合编号需要选择两个不同的列。';
    return;
  }
  const trim = get('lookup-trim').checked;
  const result = JSON.parse(reconcile_csv_options(ledger.master.handle, ledger.detail.handle, JSON.stringify(masterKeys), JSON.stringify(detailKeys), 5, trim, false));
  if (!result.complete) { get('lookup-status').textContent = result.message; return; }
  const report = result.report;
  latestAudit = {version, master_columns:masterKeys, detail_columns:detailKeys, max_examples:5, trim_keys:trim, ...result};
  get('lookup-totals').textContent = '台账 ' + report.master_rows + ' 条，明细 ' + report.detail_rows + ' 条。其中 ' + report.matched + ' 条明细唯一匹配，' + (report.detail_rows-report.matched) + ' 条明细需要处理。';
  const comparable = report.detail_rows - report.empty_reference.count;
  const overlap = report.matched + report.ambiguous_reference.count;
  const warn = report.master_rows > report.empty_master.count && comparable > 0 && overlap * 3 <= comparable;
  get('lookup-warning').hidden = !warn;
  if (warn) {
    const counts = comparable + ' 条已填编号的明细中，有 ' + overlap + ' 条能在台账中找到。';
    const hint = overlap === 0 ? '两列没有共同编号。' : '只有少量明细编号出现在台账中。';
    get('lookup-warning-text').textContent = hint + counts + '请核对所选列。如果台账确实缺少记录，可以保留当前选列。';
  }
  const affected = preview.master.whitespace_rows + preview.detail.whitespace_rows;
  get('lookup-policy-result').textContent = trim ? '已忽略首尾空白，影响 ' + affected + ' 条记录。报告保留原始编号。' :
    (affected ? '严格匹配。有 ' + affected + ' 条记录的编号含首尾空白。' : '严格匹配。');
  get('lookup-totals').textContent += ' 台账另有 ' + report.duplicate_master.count + ' 条重复登记、' + report.empty_master.count + ' 条漏填编号。';
  const findings = get('lookup-findings');
  findings.replaceChildren();
  for (const [key,title,action,side] of findingLabels) {
    const group = report[key];
    if (!group.count) continue;
    const box = document.createElement('details');
    const heading = document.createElement('summary');
    heading.textContent = title + '（' + group.count + '）';
    const tip = document.createElement('p');
    tip.textContent = action;
    const list = document.createElement('ul');
    for (const item of group.examples) {
      const li = document.createElement('li');
      const value = item.key.map(v => v === '' ? '〈空〉' : JSON.stringify(v)).join(' + ');
      li.textContent = side + '第 ' + lineSpan(item.lines) + ' 行 · ' + value;
      if (item.master_lines.length) li.textContent += ' → 台账第 ' + item.master_lines.map(lineSpan).join('、') + ' 行';
      list.append(li);
    }
    if (group.count > group.examples.length) tip.textContent += ' 仅列出前 5 个位置。';
    box.append(heading,tip,list); findings.append(box);
  }
  get('lookup-result').hidden = false;
  get('lookup-result-title').focus();
}

get('lookup-form').onsubmit = event => { event.preventDefault(); showAudit(); };
get('lookup-save').onclick = () => download('moonfriction-reconciliation.json','application/json',JSON.stringify(latestAudit,null,2)+'\n');
get('lookup-csv').onclick = () => {
  const {master_columns, detail_columns, trim_keys} = latestAudit;
  const out = JSON.parse(reconcile_csv_options(ledger.master.handle, ledger.detail.handle, JSON.stringify(master_columns), JSON.stringify(detail_columns), 0, trim_keys, true));
  if (out.complete) download('moonfriction-issues.csv','text/csv;charset=utf-8',out.csv);
  else get('lookup-status').textContent = out.message;
};
get('lookup-demo').onclick = () => {
  for (const s of sides) { revisions[s]++; ledger[s] = null; readFailures[s] = null; chosenPrimary[s] = null; }
  get('lookup-composite').checked = false;
  get('lookup-trim').checked = false;
  setLookupFile('master','设备台账（合成样例）',auditDemo.master);
  setLookupFile('detail','借用记录（合成样例）',auditDemo.detail);
  get('master-key').value = '设备编号';
  get('detail-key').value = '设备号';
  refreshPreview();
  showAudit();
};
