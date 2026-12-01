import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
import {chromium} from 'playwright-core';

const artifact = path.resolve(process.argv[2] ?? 'work/trial/index.html');
const html = await readFile(artifact);
const server = createServer((req, res) => {
  if (req.url !== '/') { res.writeHead(404).end(); return; }
  res.setHeader('Content-Type', 'text/html; charset=utf-8');
  res.end(html);
});
await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));
const root = 'http://127.0.0.1:' + server.address().port + '/';
let browser;
try {
  browser = await chromium.launch({channel:'chrome'});
  const errors = [];
  for (const offline of [false, true]) {
    const context = await browser.newContext({viewport: {width:390,height:844}, offline});
    const page = await context.newPage();
    page.on('pageerror', err => errors.push(err.message));
    page.setDefaultTimeout(8000);
    const unexpected = [];
    await page.route(/^https?:/, route => {
      if (!offline && route.request().url() === root && route.request().isNavigationRequest()) return route.continue();
      unexpected.push(route.request().method() + ' ' + route.request().url()); return route.abort();
    });
    await page.goto(offline ? pathToFileURL(artifact).href : root);
    const btn = name => page.getByRole('button',{name, exact:true});
    await btn('运行时区样例').click();
    await page.getByText('共比较 312 条记录。', {exact:false}).waitFor();
    assert.equal(await page.locator('#newbad').textContent(),'34');
    assert.match(await page.locator('#rule-diff').innerText(), /旧规则「不限字符数」 → 新规则「最多 2 个字符」/);
    await page.getByText('查看原行',{exact:true}).first().click();
    await page.getByText(/Asia\/Dubai,"AE,OM,RE,SC,TF"/).waitFor();
    await btn('交换新旧规则').click();
    assert.equal(await page.locator('#newgood').textContent(),'34');
    assert.match(await page.locator('tbody tr').first().innerText(), /旧规则拒绝/);
    assert.match(await page.locator('#rule-diff').innerText(), /旧规则「最多 2 个字符」 → 新规则「不限字符数」/);
    await page.getByLabel('新规则',{exact:true}).selectOption('required');
    await btn('比较新旧规则').click();
    await page.getByText(/两版对这个字段的设置相同/).waitFor();
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    assert.ok(await fits(), 'mobile horizontal overflow');

    const load = async (name, bytes) => {
      const event = page.waitForEvent('filechooser');
      await btn('选择 CSV 文件').click();
      await (await event).setFiles({name, mimeType:'text/csv', buffer:bytes});
    };
    const name = '自用 借阅表.csv';
    const csv = '\uFEFF借阅编号,备注\r\n001,"第一行\r\n第二行"\r\n002,已还\r\n001,待核对\r\n';
    await load(name,Buffer.from(csv));
    await page.getByText(name,{exact:true}).waitFor();
    await page.getByLabel('字段',{exact:true}).selectOption('借阅编号');
    await page.getByLabel('新规则',{exact:true}).selectOption('unique');
    await btn('比较新旧规则').click();
    assert.equal(await page.locator('#newbad').textContent(),'1');
    const row = page.locator('tbody tr');
    assert.deepEqual(await row.locator('td').allTextContents().then(v=>v.slice(0,3)), ['新增失败','5','借阅编号']);
    await row.getByText('首次出现于 CSV 第 2–3 行',{exact:true}).waitFor();
    assert.match(await row.innerText(), /旧规则通过，新规则拒绝/);
    await row.getByText('查看原行').click();
    assert.equal(await row.locator('pre').first().textContent(), '001,"第一行\n第二行"');
    await row.getByText('001,待核对',{exact:true}).waitFor();
    const download = async name => {
      const pending = page.waitForEvent('download');
      await btn(name).click();
      const file = await pending;
      return readFile(await file.path(),'utf8');
    };
    const schema = JSON.parse(await download('下载当前目标规则'));
    assert.equal(schema.fields[0].type, 'string');
    assert.equal(schema.fields[0].constraints.unique, true);
    const note = await download('下载试用记录');
    assert.match(note,/新增失败 1/);
    assert.doesNotMatch(note,/借阅编号|待核对|001|借阅表/);
    await btn('交换新旧规则').click();
    assert.match(await page.locator('#rule-diff').innerText(), /旧规则「值不能重复」 → 新规则「允许重复」/);
    assert.match(await row.innerText(), /旧规则拒绝，新规则通过/);
    await row.getByText('首次出现于 CSV 第 2–3 行',{exact:true}).waitFor();
    assert.equal((JSON.parse(await download('下载当前目标规则')).fields[0].constraints ?? {}).unique, undefined);
    assert.ok(await fits(), 'duplicate details overflow on mobile');
    await page.getByLabel('新规则',{exact:true}).selectOption('required');
    assert.ok(await page.locator('#result').isHidden(), 'outdated report stayed visible');
    await btn('比较新旧规则').click();
    assert.equal(await page.locator('#newbad').textContent(),'0');
    await page.getByText(/这条规则改动没有改变任何记录的通过状态/).waitFor();
    await load('bad.csv',Buffer.from([0xff,0xfe,0xff]));
    await page.getByRole('status').filter({hasText:'UTF-8'}).waitFor();
    assert.ok(await page.locator('#result').isHidden());
    await load('large.csv',Buffer.alloc(1024*1024+1,65));
    await page.getByRole('status').filter({hasText:'超过 1 MiB'}).waitFor();
    await btn('运行时区样例').click();
    assert.equal(await page.locator('#newbad').textContent(),'34');
    await page.getByRole('link',{name:'两表对账', exact:true}).click();
    await btn('试用设备借用样例').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /1 条明细唯一匹配，3 条明细需要处理/);
    await page.getByText('明细对应多条台账记录（1）',{exact:true}).click();
    await page.getByText('明细第 3 行 · "002" → 台账第 3–4、5 行',{exact:true}).waitFor();
    assert.ok(await fits());
    const audit = JSON.parse(await download('下载对账报告（含编号和行号）'));
    assert.equal(audit.report.unused_master_keys.examples[0].key[0],'003');
    assert.deepEqual(audit.report.ambiguous_reference.examples[0].master_lines,[[3,4],[5,5]]);
    assert.doesNotMatch(JSON.stringify(audit),/投影仪|设备台账（合成样例）/);
    const upload = (side, csv) => page.locator('#'+side+'-file').setInputFiles({
      name:side+'.csv', mimeType:'text/csv', buffer:Buffer.from(csv)
    });
    await upload('master','site,id\r\nA,01\r\nB,01');
    await page.getByText(/台账 · master.csv/).waitFor();
    assert.ok(await page.locator('#lookup-result').isHidden());
    await upload('detail','branch,ref\nA,01\nB,1');
    await page.getByText(/明细 · detail.csv/).waitFor();
    await page.getByLabel('按两列组合匹配').check();
    await page.getByLabel('台账编号列').selectOption('site');
    await page.getByLabel('台账第二列').selectOption('id');
    await page.getByLabel('明细编号列').selectOption('branch');
    await page.getByLabel('明细第二列').selectOption('ref');
    await btn('开始对账').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /1 条明细唯一匹配，1 条明细需要处理/);
    await upload('detail','branch,ref\nA,01\nB,01');
    await page.locator('#lookup-form').waitFor({state:'visible'});
    await btn('开始对账').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /2 条明细唯一匹配，0 条明细需要处理/);
    await page.getByLabel('台账第二列').selectOption('site');
    await btn('开始对账').click();
    await page.locator('#lookup-status').getByText('组合编号需要选择两个不同的列。').waitFor();
    assert.ok(await page.locator('#lookup-result').isHidden());
    await upload('detail','branch,ref\n"unclosed');
    await page.locator('#lookup-status').getByText(/明细读取失败/).waitFor();
    assert.ok(await page.locator('#lookup-form').isHidden());
    await upload('detail','branch,ref\nA,01\nB,01');
    await page.getByText(/明细 · detail.csv/).waitFor();
    await page.getByLabel('按两列组合匹配').check();
    await page.getByLabel('台账第二列').selectOption('id');
    await btn('开始对账').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /2 条明细唯一匹配，0 条明细需要处理/);
    await page.getByRole('link',{name:'单表规则',exact:true}).click();
    await page.locator('#single-pane').waitFor({state:'visible'});
    assert.deepEqual(unexpected,[]);
    await context.close();
    console.log((offline ? 'Offline HTML' : 'HTTP site') + ': demo, reverse, custom CSV, duplicate evidence, two-table fixtures, composite-key correction, downloads and error recovery passed');
  }
  assert.deepEqual(errors, []);
} finally {
  try { await browser?.close(); } finally { await new Promise(resolve => server.close(resolve)); }
}
