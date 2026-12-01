const auditDemo = @@AUDIT@@;
const ledger = {master:null, detail:null};
const revisions = {master:0, detail:0};
let latestAudit;
const sides = ['master', 'detail'];
const tableLabels = {master:'台账', detail:'明细'};

function selectMode(focus = false) {
  const lookup = location.hash === '#reconcile';
  get('single-pane').hidden = lookup;
  get('lookup-pane').hidden = !lookup;
  get('mode-rules').removeAttribute('aria-current');
  get('mode-lookup').removeAttribute('aria-current');
  get(lookup ? 'mode-lookup' : 'mode-rules').setAttribute('aria-current', 'page');
  if (focus && lookup) get('lookup-title').focus();
}
window.addEventListener('hashchange', () => selectMode(true));
selectMode();

function clearAudit() {
  latestAudit = null;
  get('lookup-result').hidden = true;
  get('lookup-status').textContent = '';
}

function refreshFiles() {
  clearAudit();
  get('lookup-files').textContent = sides.filter(s => ledger[s]).map(s => tableLabels[s] + ' · ' + ledger[s].name).join('　');
  get('lookup-form').hidden = !ledger.master || !ledger.detail;
  const check = get('lookup-composite');
  const singleColumn = sides.some(s => ledger[s] && ledger[s].columns.length < 2);
  check.disabled = singleColumn || sides.some(s => !ledger[s]);
  if (singleColumn) check.checked = false;
  get('lookup-extra').hidden = !check.checked;
}

function setLookupFile(side, name, csv) {
  const handle = open_lookup_csv(tableLabels[side], csv);
  const parsed = JSON.parse(lookup_columns_json(handle));
  if (!parsed.ok) throw Error('请检查表头、引号和每行的列数。' + parsed.message);
  const columns = parsed.columns;
  const other = side === 'master' ? 'detail' : 'master';
  const previousKey = get(side + '-key').value;
  const previousExtra = get(side + '-extra').value;
  const preferred = columns.includes(previousKey) ? previousKey : get(other + '-key').value;
  for (const suffix of ['-key','-extra']) options(get(side + suffix), columns.map(c => [c,c]));
  const key = get(side + '-key');
  if (columns.includes(preferred)) key.value = preferred;
  const second = columns.includes(previousExtra) && previousExtra !== key.value ? previousExtra : columns.find(c => c !== key.value);
  if (second !== undefined) get(side + '-extra').value = second;
  ledger[side] = {name, handle, columns};
  refreshFiles();
}

for (const side of sides) {
  get(side + '-file').onchange = async event => {
    const input = event.currentTarget;
    const file = input.files[0];
    input.value = '';
    if (!file) return;
    const revision = ++revisions[side];
    ledger[side] = null;
    refreshFiles();
    try {
      if (file.size > 1024 * 1024) throw Error('文件超过 1 MiB。');
      const bytes = await file.arrayBuffer();
      if (revision !== revisions[side]) return;
      let csv;
      try { csv = new TextDecoder('utf-8', {fatal:true}).decode(bytes); }
      catch { throw Error('请另存为 UTF-8 CSV。'); }
      setLookupFile(side, file.name, csv);
    } catch (error) {
      if (revision === revisions[side]) get('lookup-status').textContent = tableLabels[side] + '读取失败。' + error.message;
    }
  };
  for (const suffix of ['-key','-extra']) get(side + suffix).onchange = clearAudit;
}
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
  const keys = side => [get(side + '-key').value, ...(get('lookup-composite').checked ? [get(side + '-extra').value] : [])];
  const masterKeys = keys('master'), detailKeys = keys('detail');
  if (sides.some(side => new Set(keys(side)).size !== keys(side).length)) {
    get('lookup-status').textContent = '组合编号需要选择两个不同的列。';
    return;
  }
  const result = JSON.parse(reconcile_csv_json(ledger.master.handle, ledger.detail.handle, JSON.stringify(masterKeys), JSON.stringify(detailKeys), 5));
  if (!result.complete) { get('lookup-status').textContent = result.message; return; }
  const report = result.report;
  latestAudit = {version, master_columns:masterKeys, detail_columns:detailKeys, max_examples:5, ...result};
  get('lookup-totals').textContent = '台账 ' + report.master_rows + ' 条，明细 ' + report.detail_rows + ' 条。其中 ' + report.matched + ' 条明细唯一匹配，' + (report.detail_rows-report.matched) + ' 条明细需要处理。';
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
get('lookup-demo').onclick = () => {
  for (const s of sides) { revisions[s]++; ledger[s] = null; }
  get('lookup-composite').checked = false;
  setLookupFile('master','设备台账（合成样例）',auditDemo.master);
  setLookupFile('detail','借用记录（合成样例）',auditDemo.detail);
  get('master-key').value = '设备编号';
  get('detail-key').value = '设备号';
  showAudit();
};
