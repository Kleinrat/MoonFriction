// Both engines receive the same unmodified CSV bytes. No expected rows are embedded.
const cases = @@CASES@@;
const byId = id => document.getElementById(id);
const ui = Object.fromEntries(['list','run','one','status','download','context','title','reason','metrics','stage','source'].map(id => [id,byId(id)]));
const results = new Map();
let selected = 0, engines;
const decode = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
const text = bytes => new TextDecoder('utf-8',{fatal:true}).decode(bytes);
async function hash(bytes) {
  const digest = await crypto.subtle.digest('SHA-256',bytes);
  return [...new Uint8Array(digest)].map(v => v.toString(16).padStart(2,'0')).join('');
}
function assert(test, reason) { if (!test) throw Error(reason); }
function token(k) { return JSON.stringify(k); }
function sqlRows(db, query) { return db.exec(query)[0]?.values || []; }
function reference(db, name, raw, keys) {
  const parsed = Papa.parse(raw,{delimiter:',',skipEmptyLines:false});
  assert(!parsed.errors.length,'独立 CSV 读取失败');
  const [header,...rows] = parsed.data;
  if (rows.at(-1)?.length === 1 && rows.at(-1)[0]==='') rows.pop();
  const indexes = keys.map(k=>header.indexOf(k));
  assert(indexes.every(i=>i>=0) && new Set(header).size===header.length,'表头或键列异常');
  db.run('CREATE TABLE '+name+' (k TEXT PRIMARY KEY, n INTEGER, cells TEXT)');
  const insert = db.prepare('INSERT INTO '+name+' VALUES (?,?,?)');
  try {
    for (const [i,row] of rows.entries()) {
      // All shipped projections have one physical line per record.
      assert(row.length===header.length && row.every(s=>!/\r|\n/.test(s)), '样本列数或物理行异常');
      const key = indexes.map(j=>row[j]);
      assert(key.every(Boolean),'空业务编号');
      insert.run([token(key),i+2,token(row)]);
    }
  } finally { insert.free(); }
  return {name,header,count:rows.length};
}
function canonical(entries) { return entries.map(token).sort().join('\n'); }
function compare(mf, db, before, after, keys, a, b) {
  const handles = [before,after].map((s,i)=>mf.open_lookup_csv(i?'after.csv':'before.csv',s));
  const result = JSON.parse(mf.compare_versions_json(...handles,token(keys)));
  assert(result.complete && result.report && !result.report.conflicts.length,'MoonFriction 无法唯一对齐记录');
  const r=result.report;
  assert(token(a.header)===token(b.header) && a.count===r.old_rows && b.count===r.new_rows,'行数或字段不同');
  const only=(x,y)=>sqlRows(db,'SELECT a.k,a.n,a.cells FROM '+x+' a LEFT JOIN '+y+' b USING(k) WHERE b.k IS NULL')
    .map(([k,n,data])=>[JSON.parse(k),n,n,JSON.parse(data)]);
  const projected=rows=>rows.map(v=>[v.key,...v.lines,a.header.map(k=>v.values[k])]);
  assert(canonical(only(a.name,b.name))===canonical(projected(r.removed)) &&
    canonical(only(b.name,a.name))===canonical(projected(r.added)), '增删记录或行号不一致');
  const expected=[];
  const diff=sqlRows(db,'SELECT k,a.n,b.n,a.cells,b.cells FROM '+a.name+' a JOIN '+b.name+' b USING(k) WHERE a.cells<>b.cells');
  for (const [k,x,y,old,now] of diff) {
    const p=JSON.parse(old), q=JSON.parse(now);
    a.header.forEach((f,i)=>{ if (p[i]!==q[i]) expected.push([JSON.parse(k),x,x,y,y,f,p[i],q[i]]); });
  }
  const actual=r.changed.flatMap(v=>v.fields.map(f=>[v.key,...v.old_lines,...v.new_lines,f.field,f.before,f.after]));
  assert(diff.length===r.changed.length && canonical(expected)===canonical(actual) &&
    r.unchanged===a.count-diff.length-r.removed.length,'变更值、行号或未变条数不一致');
  return r;
}
async function verify(item) {
  const [mf,SQL]=await (engines ??= Promise.all([import('@@CORE@@'), initSqlJs({wasmBinary:decode('@@WASM@@')})]));
  const bytes=[decode(item.before),decode(item.after)];
  assert(await hash(bytes[0])===item.hashes[0] && await hash(bytes[1])===item.hashes[1],'样本 SHA-256 与发布记录不一致');
  const [a,b]=bytes.map(text);
  // Parse the two projections once per case. Three independent joins
  // still check the forward, reverse and self-comparison reports.
  const db=new SQL.Database(), keys=item.meta.keys;
  let r;
  try {
    db.run('BEGIN');
    const prior=reference(db,'prior',a,keys), current=reference(db,'current',b,keys);
    db.run('COMMIT');
    r=compare(mf,db,a,b,keys,prior,current);
    compare(mf,db,b,a,keys,current,prior);
    const control=compare(mf,db,b,b,keys,current,current);
    assert(control.unchanged===r.new_rows,'更正版自比不一致');
  } finally { db.close(); }
  assert(token([r.old_rows,r.new_rows,r.added.length,r.removed.length,r.changed.length,
    r.changed.reduce((n,v)=>n+v.fields.length,0)])===token(item.scope),'更正范围与记录不符');
  return {id:item.id,kind:item.kind,metadata:item.meta,projected_sha256:item.hashes,
    verified:['forward','reverse','corrected_control'],comparison:r};
}
function el(tag,label) {
  const node=document.createElement(tag);
  if (label!==undefined) node.textContent=label;
  return node;
}
function link(label,url) {
  const anchor=el('a',label);
  anchor.href=url;
  anchor.target='_blank';
  anchor.rel='noopener noreferrer';
  return anchor;
}
function evidence(r) {
  const rows=[];
  for (const entry of r.changed) for (const f of entry.fields)
    rows.push([entry.key.join(' / '),f.field,f.before||'（空）',f.after||'（空）',entry.old_lines[0]+' → '+entry.new_lines[0]]);
  for (const type of ['removed','added']) for (const e of r[type]) {
    const value=Object.values(e.values).join(' · ');
    rows.push([e.key.join(' / '),type==='added'?'新增':'删除',type==='added'?'—':value,type==='added'?value:'—',
      type==='added'?'— → '+e.lines[0]:e.lines[0]+' → —']);
  }
  const scroll=el('div'), table=el('table'), tr=el('tr');
  scroll.className='scroll'; scroll.tabIndex=0;
  for (const label of ['业务键','变更项','更正前','更正后','样本行号']) tr.append(el('th',label));
  table.createTHead().append(tr);
  const body=table.createTBody();
  for (const row of rows) {
    const line=body.insertRow();
    for (const cell of row) line.insertCell().textContent=cell;
  }
  scroll.append(table);
  ui.stage.replaceChildren(scroll,el('p','已核对 '+rows.length+' 处差异。行号对应本页 CSV，包含表头。'));
}
function markResults() {
  for (const [i,button] of Array.from(ui.list.children).entries()) {
    if (selected===i) button.setAttribute('aria-current','true'); else button.removeAttribute('aria-current');
    const state=results.get(cases[i].id);
    const icon=button.lastChild;
    icon.textContent=state?.error?'!':state?'✓':'';
    icon.className=state?.error?'bad':'';
  }
}
function render() {
  const item=cases[selected], m=item.meta, found=results.get(item.id), r=found?.comparison;
  markResults();
  const synthetic=item.kind==='synthetic';
  ui.context.textContent=(synthetic?'合成样本':'公开更正')+'　/　'+m.publisher;
  ui.title.textContent=m.title;
  ui.reason.textContent=m.explanation;
  ui.metrics.replaceChildren();
  for (const [label,value] of [['样本行数',r?r.old_rows+' → '+r.new_rows:null],['新增',r?.added.length],
    ['删除',r?.removed.length],['修改',r?.changed.length],['未变',r?.unchanged]]) {
    const cell=el('div');cell.append(el('b',value??'—'),el('span',label));ui.metrics.append(cell);
  }
  if (r) evidence(r);
  else ui.stage.replaceChildren(el('p',found?.error || '运行后查看业务键、变化值和样本行号。'));
  const details=el('details');
  details.append(el('summary','样本范围、SHA-256 和许可'),el('p',m.selection),el('p','业务键　'+m.keys.join(' + ')));
  for (const [i,side] of ['before','after'].entries()) {
    const label=i?'更正后':'更正前';
    const a=el('a','下载'+label+'样本');
    a.download=item.id+'-'+side+'.csv'; a.href='data:text/csv;base64,'+item[side];
    const sourceHash=synthetic?'':'原件　'+m[side+'_sha256']+'\n';
    details.append(a,el('pre',sourceHash+'样本　'+item.hashes[i]));
  }
  details.append(el('p',m.license));
  if (synthetic) {
    ui.source.replaceChildren(link('历史背景（与样本数据无关）↗',m.record_url),details);
  } else {
    ui.source.replaceChildren(link('更正记录 ↗',m.record_url),'　',link('原件 A ↗',m.before_url),'　',link('原件 B ↗',m.after_url),details);
  }
}
for (const [i,item] of cases.entries()) {
  const button=el('button');
  button.append(el('small',String(i+1).padStart(2,'0')),el('span',item.label),el('b'));
  button.onclick=()=>{selected=i;render();};
  ui.list.append(button);
}
async function run(items) {
  ui.run.disabled=ui.one.disabled=true;
  ui.download.hidden=true;
  ui.status.className='';
  if (items.length>1) {
    results.clear();
    render();
  }
  let done=0;
  for (const item of items) {
    ui.status.textContent='正在核对 '+(done+1)+' / '+items.length+'　'+item.label;
    await new Promise(resolve=>setTimeout(resolve,10));
    try { results.set(item.id,await verify(item)); }
    catch (e) { results.set(item.id,{id:item.id,kind:item.kind,error:String(e.message||e)}); }
    done++;
    if (item===cases[selected]) render(); else markResults();
  }
  ui.run.disabled=ui.one.disabled=false;
  ui.download.hidden=false;
  const errors=[...results.values()].filter(r=>r.error);
  ui.status.className=errors.length?'fail':'pass';
  ui.status.textContent=errors.length?
    '有 '+errors.length+' 例未通过，查看标记 ! 的案例。'+errors[0].error:
    '已通过 '+results.size+' / '+cases.length+' 例　·　'+results.size*3+' 次比较，MoonFriction 和 SQLite 结果一致。';
}
ui.download.onclick=()=>{
  const rows=[...results.values()];
  const kind=rows.every(row=>row.kind===rows[0].kind)?rows[0].kind:'mixed';
  const payload={version:'@@VERSION@@',kind,cases:rows};
  const a=el('a');
  a.download='MoonFriction-@@VERSION@@-corrections.json';
  a.href=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}));
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
ui.one.onclick=()=>run([cases[selected]]);
ui.run.onclick=()=>run(cases);
ui.status.textContent='已载入 7 组公开更正和 1 组合成时刻表。可按案例查看出处，或复验全部。';
render();
