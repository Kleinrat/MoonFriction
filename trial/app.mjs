import {open_group_count_csv, compare_group_count_streams, diagnose_versions_json, open_lookup_csv, lookup_columns_json, lookup_preview_json, reconcile_csv_options, infer_json, open_csv_stream_dialect, open_schema_impact_csv, push_csv_chunk, finish_csv_stream} from '@@CORE@@';

const demo = @@DEMO@@;
const version = '@@VERSION@@';
const get = id => document.getElementById(id);
if (location.protocol === 'http:' || location.protocol === 'https:') {
  get('austria-replay').href = './austria/';
}
const labels = {required:'必须填写', unique:'值不能重复', maxLength:'最多字符数'};
const reasons = {required:'缺少必填值', unique:'值重复', maxLength:'超过字符上限',
  type:'类型不匹配', 'row-width':'列数不一致', 'primary-key-duplicate':'主键重复'};
let data, comparison, generation = 0;

function reset() {
  generation++;
  data = comparison = null;
  get('editor').hidden = get('result').hidden = true;
  get('status').textContent = '';
  return generation;
}

function invalidate() {
  comparison = null;
  get('result').hidden = true;
  get('status').textContent = '';
}

function options(select, pairs) {
  select.replaceChildren(...pairs.map(([value, label]) => new Option(label, value)));
}

function fieldChanged(preferred) {
  invalidate();
  const field = data.schema.fields[get('field').selectedIndex];
  const keys = field.type === 'string' ? ['required', 'unique', 'maxLength'] : ['required', 'unique'];
  options(get('rule'), keys.map(key => [key, labels[key]]));
  if (keys.includes(preferred)) get('rule').value = preferred;
  ruleChanged();
}

function ruleChanged() {
  invalidate();
  const length = get('rule').value === 'maxLength';
  get('bound-label').hidden = !length;
  get('bound').disabled = !length;
}

function showEditor(next) {
  data = next;
  options(get('field'), data.schema.fields.map(f => [f.name, f.name]));
  get('dataset').textContent = data.name;
  get('baseline').textContent = data.note;
  get('editor').hidden = false;
  if (data.sample) get('field').value = 'country_codes';
  get('bound').value = '2';
  fieldChanged(data.sample ? 'maxLength' : 'required');
}

function showProblem(message) {
  get('status').textContent = message;
  get('result').hidden = true;
}

function ruleText(rule, value) {
  if (rule === 'required') return value ? '必须填写' : '允许留空';
  if (rule === 'unique') return value ? '值不能重复' : '允许重复';
  return value == null ? '不限字符数' : '最多 ' + value + ' 个字符';
}

function lineSpan(lines) {
  return lines[0] === lines[1] ? String(lines[0]) : lines.join('–');
}

function sourceDetail(lines, first) {
  const detail = document.createElement('details');
  const toggle = document.createElement('summary');
  toggle.textContent = '查看原行';
  detail.append(toggle);
  detail.ontoggle = () => {
    if (!detail.open || detail.childElementCount > 1) return;
    data.physicalLines ??= data.csv.split(/\r\n|\r|\n/);
    const entries = first ? [['首次出现', first], ['本次重复', lines]] : [['本条记录', lines]];
    for (const [label, span] of entries) {
      const caption = document.createElement('div');
      caption.textContent = label + ' · CSV 第 ' + lineSpan(span) + ' 行';
      const pre = document.createElement('pre');
      const text = data.physicalLines.slice(span[0] - 1, span[1]).join('\n');
      pre.textContent = text.length > 400 ? text.slice(0, 400) + '…（已截短）' : text;
      detail.append(caption, pre);
    }
  };
  return detail;
}

function compare(reversed = false) {
  const target = structuredClone(data.schema);
  const field = target.fields[get('field').selectedIndex];
  const rule = get('rule').value;
  const value = rule === 'maxLength' ? get('bound').valueAsNumber : true;
  if (rule === 'maxLength' && (!Number.isInteger(value) || value < 0 || value > 2147483647)) {
    throw Error('请输入 0 到 2147483647 之间的整数。');
  }
  field.constraints = {...field.constraints, [rule]:value};
  const [before, after] = reversed ? [target, data.schema] : [data.schema, target];
  const session = open_schema_impact_csv(JSON.stringify(before), JSON.stringify(after), data.name, '{}', 5);
  push_csv_chunk(session, data.csv);
  const report = JSON.parse(finish_csv_stream(session));
  if (!report.complete) throw Error('比较未完成。请检查表头、分隔符和引号。' + (report.errors?.[0]?.message ?? ''));
  comparison = {summary: report.impact, reversed, after, rule};
  const s = report.impact;
  const describe = schema => ruleText(rule, schema.fields[get('field').selectedIndex].constraints?.[rule]);
  const oldRule = describe(before), newRule = describe(after);
  get('rule-diff').textContent = field.name + ' · 旧规则「' + oldRule + '」 → 新规则「' + newRule + '」';
  get('summary').textContent = (reversed ? '已交换新旧规则。' : '') + '共比较 ' + s.rows + ' 条记录。';
  for (const [id, key] of [['newbad','newly_invalid'],['newgood','newly_valid'],['bothok','accepted_by_both'],['bothbad','invalid_in_both']]) {
    get(id).textContent = s[key];
  }
  if (data.sample && rule === 'maxLength' && field.name === 'country_codes' && value === 2) {
    get('summary').textContent += reversed
      ? ' 放宽长度后，使用多个国家代码的记录恢复通过。'
      : ' 一个时区可能对应多个国家。请确认业务确实只允许单个代码，再采用这条规则。';
  }
  const container = get('examples');
  container.replaceChildren();
  const samples = [...s.regressions.map(e => ['新增失败',e]), ...s.recoveries.map(e => ['恢复通过',e])];
  if (!samples.length) {
    container.textContent = oldRule === newRule
      ? '两版对这个字段的设置相同。可以换一条规则再比较。'
      : '这条规则改动没有改变任何记录的通过状态。';
  } else {
    get('examples-title').textContent = '受影响的记录（每类最多显示 5 条）';
    const table = document.createElement('table');
    const headings = table.createTHead().insertRow();
    for (const label of ['变化','CSV 行号','字段','原因']) {
      const th = document.createElement('th'); th.scope = 'col'; th.textContent = label; headings.append(th);
    }
    const body = table.createTBody();
    for (const [change,{diagnostic, lines, first_occurrence_lines: first}] of samples) {
      const row = body.insertRow();
      for (const cell of [change, lineSpan(lines), diagnostic.field || '整行']) row.insertCell().textContent = cell;
      const reason = row.insertCell();
      const verdict = change === '恢复通过' ? '旧规则拒绝，新规则通过' : '旧规则通过，新规则拒绝';
      reason.textContent = verdict + '（' + (reasons[diagnostic.code] ?? diagnostic.code) + '）';
      if (first) {
        const origin = document.createElement('div');
        origin.textContent = '首次出现于 CSV 第 ' + lineSpan(first) + ' 行';
        reason.append(origin);
      }
      reason.append(sourceDetail(lines, first));
    }
    container.append(table);
  }
  if (!samples.length) get('examples-title').textContent = '受影响的记录';
  get('status').textContent = '';
  get('result').hidden = false;
  get('result-title').focus();
}

function runComparison(reversed) {
  try { compare(reversed); } catch (error) { comparison = null; showProblem(error.message); }
}

get('demo').onclick = () => {
  reset();
  showEditor({csv: demo.csv, schema:demo.schema, name:'IANA 2025b · zones.csv', sample:true,
    note:'以 IANA 样例附带的规则为起点；可更换字段或规则再比较。'});
  runComparison(false);
};

get('choose').onclick = () => get('file').click();
get('file').onchange = async () => {
  const file = get('file').files[0];
  get('file').value = '';
  if (!file) return;
  const ticket = reset();
  try {
    if (file.size > 1024 * 1024) throw Error('文件超过 1 MiB。请另存一份较小的样本，或改用命令行。');
    let csv;
    const bytes = await file.arrayBuffer();
    if (ticket !== generation) return;
    try { csv = new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes); }
    catch { throw Error('文件编码不符合 UTF-8。请另存为 CSV UTF-8 后重新选择。'); }
    if (!csv.trim()) throw Error('CSV 是空的。请保留字段名表头后重试。');
    const inferred = JSON.parse(infer_json(JSON.stringify({
      package_name:'trial',resource_name:'table',path:'table.csv',csv,sample_limit:100
    })));
    if (!inferred.ok) throw Error('无法读取 CSV。请检查空白或重复的表头、逗号和引号。' + (inferred.errors?.[0]?.message ?? ''));
    // Inference consumes a file signature. The streaming comparison expects decoded content.
    showEditor({name:file.name, csv:csv.replace(/^\uFEFF/, ''), schema:inferred.descriptor.resources[0].schema, sample:false,
      note:'旧规则按前 ' + inferred.sampled_rows + ' 条记录推断字段类型。选一条新规则后，将比较全部 ' + inferred.total_rows + ' 条记录。'});
    get('rules-title').focus();
  } catch (error) {
    if (ticket !== generation) return;
    const reason = error instanceof DOMException ? '无法读取该文件，请重新选择。' : error.message;
    showProblem('「' + file.name + '」' + reason);
  }
};
get('field').onchange = () => fieldChanged();
get('rule').onchange = ruleChanged;
get('bound').oninput = invalidate;
get('rules').onsubmit = event => { event.preventDefault(); runComparison(false); };
get('swap').onclick = () => runComparison(!comparison.reversed);

function download(name, type, text) {
  const url = URL.createObjectURL(new Blob([text], {type}));
  const a = document.createElement('a');
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
get('save').onclick = () => download('table-schema.json','application/json',JSON.stringify(comparison.after,null,2)+'\n');
get('record').onclick = () => {
  const {summary:s,rule,reversed} = comparison;
  const lines = ['# MoonFriction 试用记录', '', '版本 ' + version,
    '数据来源 ' + (data.sample ? '内置 IANA 样例' : '自选 CSV'),
    '试验规则 ' + labels[rule], '比较方向 ' + (reversed ? '交换后' : '初始规则到新规则'),
    '总记录数 ' + s.rows, '新增失败 ' + s.newly_invalid, '恢复通过 ' + s.newly_valid,
    '始终通过 ' + s.accepted_by_both, '两版均失败 ' + s.invalid_in_both, '',
    '## 我想检查什么', '', '## 结果是否符合预期，我会怎样处理', '', '## 遇到的困难或建议', ''];
  download('moonfriction-trial.md','text/markdown;charset=utf-8',lines.join('\n'));
};
