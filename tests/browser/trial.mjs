import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
import {launch, simulateOffline} from './engine.mjs';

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
  browser = await launch();
  const errors = [];
  for (const offline of [false, true]) {
    const context = await browser.newContext({viewport: {width:390,height:844}, offline:simulateOffline(offline)});
    const page = await context.newPage();
    page.on('pageerror', err => errors.push(err.message));
    page.setDefaultTimeout(8000);
    const unexpected = [];
    await page.route(/^https?:/, route => {
      if (!offline && route.request().url() === root && route.request().isNavigationRequest()) return route.continue();
      unexpected.push(route.request().method() + ' ' + route.request().url()); return route.abort();
    });
    await page.goto(offline ? pathToFileURL(artifact).href : root);
    const replayLink = page.getByRole('link', {name:'复验补回的 11 场比赛'});
    assert.equal(await replayLink.evaluate(link => link.href),
      offline ? 'https://kleinrat.github.io/MoonFriction/austria/' : root + 'austria/');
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
    const signedKey = '\uFEFFid';
    await load('signed-rules.csv', Buffer.from('\uFEFF' + signedKey + ',id\nA,one\nA,two\n'));
    await page.getByText('signed-rules.csv', {exact:true}).waitFor();
    const fieldPicker = page.getByLabel('字段', {exact:true});
    assert.deepEqual(await fieldPicker.locator('option').evaluateAll(opts => opts.map(o => o.value)),
      [signedKey, 'id']);
    await fieldPicker.selectOption({value:signedKey});
    await page.getByLabel('新规则', {exact:true}).selectOption('unique');
    await btn('比较新旧规则').click();
    assert.equal(await page.locator('#newbad').textContent(), '1');
    const signedSchema = JSON.parse(await download('下载当前目标规则'));
    assert.equal(signedSchema.fields[0].name, signedKey);
    assert.equal(signedSchema.fields[0].constraints.unique, true);
    await fieldPicker.selectOption({value:'id'});
    await page.getByLabel('新规则', {exact:true}).selectOption('unique');
    await btn('比较新旧规则').click();
    assert.equal(await page.locator('#newbad').textContent(), '0');
    await load('bad.csv',Buffer.from([0xff,0xfe,0xff]));
    await page.getByRole('status').filter({hasText:/「bad\.csv」.*UTF-8/}).waitFor();
    assert.ok(await page.locator('#result').isHidden());
    await load('large.csv',Buffer.alloc(1024*1024+1,65));
    await page.getByRole('status').filter({hasText:/「large\.csv」.*超过 1 MiB/}).waitFor();
    await page.evaluate(() => {
      const read = File.prototype.arrayBuffer;
      File.prototype.arrayBuffer = function () {
        File.prototype.arrayBuffer = read;
        return Promise.reject(new DOMException('Could not read', 'NotReadableError'));
      };
    });
    await load('打不开.csv',Buffer.from('id\n1\n'));
    await page.getByRole('status').filter({hasText:'「打不开.csv」无法读取该文件，请重新选择。'}).waitFor();
    await btn('运行时区样例').click();
    assert.equal(await page.locator('#newbad').textContent(),'34');
    await page.getByRole('link',{name:'两表对账', exact:true}).click();
    await btn('试用设备借用样例').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /1 条明细唯一匹配，3 条明细需要处理/);
    await page.getByText('明细对应多条台账记录（1）',{exact:true}).click();
    await page.getByText('明细第 3 行 · "002" → 台账第 3–4、5 行',{exact:true}).waitFor();
    assert.ok(await fits());
    const audit = JSON.parse(await download('下载 JSON 摘要'));
    assert.equal(audit.report.unused_master_keys.examples[0].key[0],'003');
    assert.deepEqual(audit.report.ambiguous_reference.examples[0].master_lines,[[3,4],[5,5]]);
    assert.doesNotMatch(JSON.stringify(audit),/投影仪|设备台账（合成样例）/);
    const upload = (side, csv, name = side+'.csv') => page.locator('#'+side+'-file').setInputFiles({
      name, mimeType:'text/csv', buffer:Buffer.from(csv)
    });
    await upload('master', '\uFEFF' + signedKey + ',id\nA,one\nB,two\n', 'signed-master.csv');
    await page.getByText(/台账 · signed-master.csv/).waitFor();
    await upload('detail', '\uFEFF' + signedKey + ',id\nB,unknown\n', 'signed-detail.csv');
    await page.getByText(/明细 · signed-detail.csv/).waitFor();
    await page.getByLabel('台账编号列').selectOption({value:signedKey});
    await page.getByLabel('明细编号列').selectOption({value:signedKey});
    await btn('开始对账').click();
    const signedAudit = JSON.parse(await download('下载 JSON 摘要'));
    assert.equal(signedAudit.report.matched, 1);
    assert.deepEqual(signedAudit.report.unused_master_keys.examples[0].key, ['A']);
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
    // Start exactly as a first-time uploader. A demo's preselected keys must not mask default selection bugs.
    await page.reload();
    // Browsers can restore checkboxes after a reload, even though the two
    // uploaded CSV handles no longer exist. Simulate this on every engine.
    await page.locator('#lookup-composite').evaluate(el => { el.checked = true; });
    await page.locator('#lookup-trim').evaluate(el => { el.checked = true; });
    const prepared = async (side, csv) => {
      await upload(side, csv);
      await page.locator('#'+side+'-name').getByText(side+'.csv',{exact:false}).waitFor();
    };
    await prepared('detail','借用编号,设备号\nL1,001  \nL2,002');
    await prepared('master','设备编号,名称\n001,投影仪\n002,相机');
    assert.equal(await page.locator('#lookup-composite').isChecked(), false);
    assert.equal(await page.locator('#master-key').inputValue(), '设备编号');
    assert.equal(await page.locator('#detail-key').inputValue(),'设备号');
    assert.match(await page.locator('#detail-preview').innerText(), /"001  "/);
    assert.ok(!(await page.locator('#lookup-trim').isChecked()));
    await btn('开始对账').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /1 条明细唯一匹配/);
    await page.getByText('明细找不到编号（1）',{exact:true}).click();
    assert.match(await page.locator('#lookup-findings details[open] li').first().innerText(), /"001  "/);
    await page.getByLabel('忽略编号首尾空白').check();
    assert.ok(await page.locator('#lookup-result').isHidden());
    await btn('开始对账').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /2 条明细唯一匹配/);
    assert.match(await page.locator('#lookup-policy-result').innerText(), /影响 1 条记录/);
    assert.equal((await download('下载全部问题 CSV')).trim().split('\r\n').length,1);
    await page.getByLabel('明细编号列').selectOption('借用编号');
    await btn('开始对账').click();
    await page.locator('#lookup-warning').waitFor({state:'visible'});
    await btn('重新选择编号列').click();
    assert.ok(await page.locator('#detail-key').evaluate(el => el === document.activeElement));
    const csvReport = await download('下载全部问题 CSV');
    assert.ok(csvReport.startsWith('\uFEFF问题分类,所在表'));
    assert.match(csvReport,/明细找不到编号,明细,2,2/);
    // Only the fourth value of this wrong column happens to match.
    await prepared('detail','借用编号,设备号\nL1,001\nL2,002\nL3,009\n001,003');
    await prepared('master','设备编号,名称\n001,投影仪\n002,测量仪\n003,相机');
    await page.getByLabel('明细编号列').selectOption('借用编号');
    await btn('开始对账').click();
    const warning = page.locator('#lookup-warning');
    assert.match(await warning.innerText(), /4 条已填编号的明细中，有 1 条能在台账中找到/);
    const beforeKeep = await download('下载全部问题 CSV');
    await btn('保留当前选列').click();
    assert.ok(await warning.isHidden());
    assert.equal(await download('下载全部问题 CSV'),beforeKeep);
    assert.equal(await page.locator('#detail-key').inputValue(),'借用编号');
    await btn('开始对账').click();
    await btn('重新选择编号列').click();
    await page.getByLabel('明细编号列').selectOption('设备号');
    await btn('开始对账').click();
    assert.ok(await warning.isHidden());
    assert.match(await page.locator('#lookup-totals').innerText(), /3 条明细唯一匹配/);

    // An ambiguous reference exists in the master. An unfilled reference is incomparable.
    await prepared('master','编号,名称\nA,一\nA,二');
    await prepared('detail','编号,名称\nA,一\nB,二\nC,三\n,四');
    await btn('开始对账').click();
    assert.match(await warning.innerText(), /3 条已填编号的明细中，有 1 条能在台账中找到/);
    await prepared('detail','编号,名称\nA,一\nB,二\n,三\n,四');
    await btn('开始对账').click();
    assert.ok(await warning.isHidden());
    await prepared('detail','编号,名称\n,一');
    await btn('开始对账').click();
    assert.ok(await warning.isHidden());

    const fileStatus = page.locator('#lookup-status');
    const failedMaster = '空台账 & 盘点.csv';
    const failedDetail = '列数错误的明细.csv';
    await upload('master','',failedMaster);
    await fileStatus.getByText(/空台账 & 盘点\.csv.*CSV 是空的/).waitFor();
    await upload('detail','id,名称\n001,一,多列',failedDetail);
    await fileStatus.getByText(/列数错误的明细\.csv.*第 2 行/).waitFor();
    assert.match(await fileStatus.innerText(), /空台账 & 盘点\.csv/);
    assert.match(await page.locator('#master-name').innerText(), /空台账 & 盘点\.csv（读取失败）/);
    assert.match(await page.locator('#detail-name').innerText(), /列数错误的明细\.csv（读取失败）/);
    await prepared('master','编号\n001');
    assert.doesNotMatch(await fileStatus.innerText(), /空台账/);
    assert.match(await fileStatus.innerText(), /列数错误的明细/);
    assert.ok(await page.locator('#lookup-form').isHidden());
    await prepared('detail','编号\n001');
    assert.equal(await fileStatus.innerText(),'');
    await btn('开始对账').click();
    assert.match(await page.locator('#lookup-totals').innerText(), /1 条明细唯一匹配/);
    await upload('master','');
    await fileStatus.getByText(/CSV 是空的，请保留表头/).waitFor();
    assert.ok(await page.locator('#lookup-result').isHidden());
    assert.ok(await fits());
    await page.getByRole('link',{name:'单表规则',exact:true}).click();
    await page.locator('#single-pane').waitFor({state:'visible'});
    await page.getByRole('link', {name:'跨列校验'}).click();
    assert.equal(await page.locator('#cycles-rules').textContent(), '7 条通过');
    await btn('把终点改成 4').click();
    assert.equal(await page.locator('#cycles-fields').textContent(), '7 条通过');
    assert.equal(await page.locator('#cycles-rules').textContent(), '1 条错误');
    assert.match(await page.locator('#cycles-diagnostic').textContent(), /文件第 4 行.*row-rule.*start_index.*end_index/);
    assert.equal(await page.locator('#cycles-line').textContent(), '4,4,4,1,2');
    assert.ok(await fits(), 'cross-column result fits mobile');
    await btn('恢复终点 5').click();
    assert.equal(await page.locator('#cycles-rules').textContent(), '7 条通过');
    assert.equal(await page.locator('#cycles-line').textContent(), '4,5,4,1,2');
    const countsURL = (offline ? pathToFileURL(artifact).href : root) + '#counts';
    await page.goto(countsURL);
    const countsResult = page.locator('#counts-result'), countRows = page.locator('#counts-table tbody tr');
    const countStatus = page.locator('#counts-status');
    assert.equal(await page.locator('#mode-counts').getAttribute('aria-current'), 'page');
    await btn('运行公交缺站样例').click();
    assert.match(await countsResult.innerText(), /1 个编号可能漏了记录/);
    assert.match(await page.locator('#counts-totals').innerText(), /上期 3 条，本期 2 条/);
    assert.deepEqual(await countRows.first().locator('td').allTextContents(), ['T1','3','2','1']);
    await page.locator('#counts-percent').fill('34');
    assert.ok(await countsResult.isHidden());
    await btn('按编号比较条数').click();
    assert.match(await countsResult.innerText(), /没有编号达到漏数提醒阈值/);
    assert.equal(await countRows.count(), 0);
    const countsFile = (side, name, content) => page.locator('#counts-' + side + '-file').setInputFiles({
      name, mimeType:'text/csv', buffer:Buffer.from(content)
    });
    await countsFile('old','上周.csv','\uFEFF备注,编号\r\n"换\r\n行",001\r\n再停,001\r\n首站,1\r\n');
    await page.locator('#counts-old-name').getByText('上周.csv').waitFor();
    assert.ok(await countsResult.isHidden());
    assert.ok(await page.locator('#counts-form').isHidden(), 'custom data was mixed with sample');
    await countsFile('new','本周.csv','编号,备注\n1,首站\n1,末站\n001,换行\n');
    await page.locator('#counts-form').waitFor();
    await page.locator('#counts-key').fill('编号');
    await page.locator('#counts-percent').fill('50');
    await btn('按编号比较条数').click();
    assert.match(await page.locator('#counts-totals').innerText(), /上期 3 条，本期 3 条/);
    assert.deepEqual(await countRows.first().locator('td').allTextContents(), ['001','2','1','1']);
    // Reusing counts for a new threshold must never reuse another column or a replaced file.
    await page.locator('#counts-key').fill('备注');
    await btn('按编号比较条数').click();
    assert.match(await page.locator('#counts-totals').innerText(), /按 备注 比较/);
    assert.deepEqual(await countRows.locator('td:first-child').allTextContents(), ['再停','换\r\n行']);
    await page.locator('#counts-key').fill('编号');
    await countsFile('new','本周.csv','编号,备注\n001,首站\n001,末站\n1,换行\n');
    await btn('按编号比较条数').click();
    assert.match(await countsResult.innerText(), /没有编号达到漏数提醒阈值/);
    await countsFile('new','缺编号.csv','编号,备注\n,"两\n行"\n');
    await btn('按编号比较条数').click();
    assert.match(await countStatus.innerText(), /无法完成比较.*缺编号.csv.*第 2–3 行.*业务编号为空/);
    assert.ok(await countsResult.isHidden());
    await countsFile('new','错列.csv','新列名\nX\n');
    await countStatus.getByText(/没有同名编号列/).waitFor();
    await countsFile('new','损坏.csv','编号,备注\n"未闭合');
    await countStatus.getByText(/损坏.csv.*引号没有闭合/).waitFor();
    await countsFile('new','超限.csv', Buffer.alloc(1024*1024+1));
    await countStatus.getByText(/超限.csv.*超过 1 MiB/).waitFor();
    assert.ok(await countsResult.isHidden());
    await countsFile('old','多条.csv','编号\n' + Array.from({length:25},(_,i) => 'A' + i).join('\n'));
    await countsFile('new','只有表头.csv','编号\n');
    await page.locator('#counts-form').waitFor();
    await btn('按编号比较条数').click();
    assert.match(await countsResult.innerText(), /25 个编号可能漏了记录/);
    assert.match(await page.locator('#counts-detail').innerText(), /前 20 个提醒，共 25 个/);
    assert.equal(await countRows.count(), 20);
    const exportedCounts = JSON.parse(await download('下载完整结果 JSON'));
    assert.equal(exportedCounts.complete, true);
    assert.equal(exportedCounts.report.changes.length, 25);
    const firstTwenty = new Set(await countRows.locator('td:first-child').allTextContents());
    const nextAlert = exportedCounts.report.changes[20];
    assert.equal(nextAlert.alert, true);
    assert.ok(!firstTwenty.has(nextAlert.key[0]), 'download omitted entries beyond the table');
    assert.deepEqual(exportedCounts.report.changes.map(change => change.key[0]).sort(),
      Array.from({length:25},(_,i) => 'A' + i).sort());
    assert.ok(await fits(), 'group counts overflow on mobile');
    await page.locator('#counts-min').fill('2');
    assert.ok(await countsResult.isHidden());
    assert.ok(await page.locator('#counts-download').isDisabled());
    // Stable product totals can hide a loss at one store and a gain at another.
    const countsKey = page.locator('#counts-key');
    const second = page.locator('#counts-second');
    const compareCounts = btn('按编号比较条数');
    await page.locator('#counts-store-demo').click();
    assert.equal(await countsKey.inputValue(),'商品');
    assert.equal(await second.inputValue(),'门店');
    assert.deepEqual((await page.locator('#counts-table thead th').allTextContents()).slice(0,2), ['商品','门店']);
    assert.deepEqual(await countRows.locator('td').allTextContents(), ['001','北店','3','1','2']);
    assert.match(await page.locator('#counts-totals').innerText(), /1 组减少，1 组增加/);
    await page.locator('#counts-all').check();
    assert.deepEqual(await countRows.locator('td').allTextContents(),
      ['001','北店','3','1','-2','001','南店','1','3','+2']);
    await page.locator('#counts-all').uncheck();
    assert.equal(await countRows.count(),1);
    const storeReport = JSON.parse(await download('下载完整结果 JSON')).report;
    assert.deepEqual(storeReport.group_by, ['商品','门店']);
    assert.deepEqual([storeReport.old_rows, storeReport.new_rows, storeReport.alert_count], [6,6,1]);
    assert.equal(storeReport.changes.find(c => c.key[0] === '001' && c.key[1] === '南店')?.delta, 2);
    assert.ok(await fits(), 'composite count results overflow on mobile');
    await page.locator('#counts-percent').fill('67');
    await compareCounts.click();
    assert.equal(await countRows.count(),0);
    await page.locator('#counts-all').check();
    assert.equal(await countRows.count(),2);
    await page.locator('#counts-percent').fill('0');
    await second.fill('');
    assert.ok(await countsResult.isHidden());
    await compareCounts.click();
    assert.match(await countsResult.innerText(), /没有编号达到漏数提醒阈值/);
    await second.fill('商品');
    await compareCounts.click();
    assert.match(await countStatus.innerText(), /不同|重复|相同/);
    assert.ok(await countsResult.isHidden());

    // Use file uploads to check both ordered key components against reordered headers.
    await countsFile('old','旧库存.csv','商品,门店,备注\n001,北店,一\n1,北店,二\n');
    await countsFile('new','新库存.csv','门店,备注,商品\n北店,一,1\n北店,二,1\n');
    await countsKey.fill('商品');
    await second.fill('门店');
    await compareCounts.click();
    assert.deepEqual(await countRows.locator('td').allTextContents(), ['001','北店','1','0','1']);
    await countsFile('new','空门店.csv','门店,备注,商品\n,"分成\n两行",001\n');
    await compareCounts.click();
    assert.match(await countStatus.innerText(), /空门店\.csv.*第 2–3 行/);
    assert.ok(await countsResult.isHidden());
    assert.ok(await page.locator('#counts-download').isDisabled());

    // A replacement file must never silently turn a composite comparison into a product-only one.
    await countsFile('new','只有商品.csv','商品\n001\n1\n');
    await countStatus.filter({hasText:'门店'}).waitFor();
    assert.equal(await second.inputValue(), '门店');
    assert.ok(await countsResult.isHidden());
    await second.fill('');
    await compareCounts.click();
    const singleReport = JSON.parse(await download('下载完整结果 JSON')).report;
    assert.deepEqual(singleReport.group_by, ['商品']);
    assert.equal(singleReport.alert_count, 0);

    // The diagnosis demo connects a missing stable key with actual child impact,
    // without attributing new, changed, or already-missing references to that loss.
    const diagResult = page.locator('#diagnosis-result');
    const diagStatus = page.locator('#diagnosis-status');
    const diagRun = btn('开始缺失与关联诊断');
    const diagDownload = page.locator('#diagnosis-download');
    const diagReport = async () => JSON.parse(await download('下载完整诊断 JSON'));
    const diagKey = page.locator('#diagnosis-key');
    const diagSecond = page.locator('#diagnosis-second');
    const withChild = page.locator('#diagnosis-with-child');
    await btn('试用门店缺失与关联诊断').click();
    assert.match(await page.locator('#diagnosis-lead').innerText(), /上期第 3 行.*B02.*订单号「A」/);
    assert.equal(await diagKey.inputValue(),'流水号');
    assert.equal(await countsKey.inputValue(),'商品');
    assert.equal(await second.inputValue(),'门店');
    assert.equal(await page.locator('#diagnosis-child-key').inputValue(),'订单号');
    assert.equal(await page.locator('#diagnosis-reference').inputValue(),'流水号');
    assert.equal(await page.locator('#diagnosis-impact-count').textContent(),'1');
    assert.match(await page.locator('#diagnosis-totals').innerText(), /上期 6 条，本期 6 条，1 组达到条数提醒阈值/);
    assert.match(await page.locator('#diagnosis-missing li').filter({hasText:'B02'}).innerText(), /上期第 3 行.*分组.*北店.*因这条记录缺失而失去匹配的编号.*「A」/);
    assert.match(await page.locator('#diagnosis-impact').innerText(), /上期已缺失，本期仍缺失/);
    assert.match(await page.locator('#diagnosis-impact').innerText(), /本期新增的关联记录找不到目标/);
    assert.match(await page.locator('#diagnosis-impact').innerText(), /原引用未变，但原有目标已缺失/);
    assert.match(await diagResult.innerText(), /不能判定.*真实业务原因/);
    const storeDiag = await diagReport();
    assert.equal(storeDiag.complete,true);
    assert.equal(storeDiag.report.counts.alert_count,1);
    assert.deepEqual(storeDiag.report.missing.find(m=>m.key[0]==='B02').affected_keys,[['A']]);
    assert.deepEqual(storeDiag.report.impact.findings.filter(f=>f.reason==='target_removed').map(f=>f.key),[['A']]);
    assert.ok(await fits(), 'diagnosis result overflows on mobile');

    // Disabling child analysis disables the stale diagnosis download. A plain
    // group-count comparison still works independently of optional child inputs.
    await compareCounts.click();
    assert.ok(await diagResult.isVisible());
    await page.locator('#diagnosis-details summary').click();
    await withChild.uncheck();
    assert.ok(await countsResult.isVisible());
    assert.ok(await diagResult.isHidden());
    assert.ok(await diagDownload.isDisabled());
    await diagRun.click();
    assert.equal((await diagReport()).report.impact,null);
    assert.equal(await page.locator('#diagnosis-impact-count').textContent(),'未检查');

    // Replace demo files with custom snapshots, including a header reorder,
    // a multi-line record, a move, and two kinds of identity conflict.
    await countsFile('old','上期实际.csv','\uFEFF区域,编号,备注\n北,001,"跨\n行"\n东,移,甲\n冲,重复,乙\n冲,重复,丙\n冲,,丁\n常,保留,戊\n');
    assert.ok(await diagResult.isHidden());
    assert.ok(await page.locator('#diagnosis-panel').isHidden(), 'sample mixed with user snapshot');
    await countsFile('new','本期实际.csv','编号,备注,区域\n1,己,北\n移,甲,西\n重复,乙,冲\n,丁,冲\n保留,戊,常\n');
    await page.locator('#diagnosis-panel').waitFor();
    await countsKey.fill('区域');
    await page.locator('#counts-min').fill('2');
    await page.locator('#diagnosis-details summary').click();
    await diagKey.fill('编号');
    await diagRun.click();
    const actualDiag = (await diagReport()).report;
    assert.equal(actualDiag.counts.alert_count,0);
    assert.deepEqual(actualDiag.missing.map(m=>[m.key,m.old_lines,m.reason]),[[['001'],[2,3],'count_offset']]);
    assert.deepEqual(actualDiag.added.map(m=>m.key),[['1']]);
    assert.deepEqual(actualDiag.moved.map(m=>m.key),[['移']]);
    assert.deepEqual(actualDiag.conflicts.map(m=>m.reason).sort(),['duplicate_key','empty_key']);
    assert.match(await page.locator('#diagnosis-missing').innerText(), /001.*上期第 2–3 行.*该分组条数没有净减少/);
    assert.match(await page.locator('#diagnosis-groups li').filter({hasText:'北'}).innerText(), /上期 1 条 → 本期 1 条.*缺失 1，新增 1/);
    assert.match(await page.locator('#diagnosis-moved li').innerText(), /移.*东.*西/);
    assert.match(await page.locator('#diagnosis-conflicts').innerText(), /编号为空.*编号重复/s);
    assert.match(await page.locator('#diagnosis-caution').innerText(), /先核对冲突/);
    await diagSecond.fill('编号');
    assert.ok(await diagResult.isHidden());
    await diagRun.click();
    assert.match(await diagStatus.innerText(), /不同的列/);
    await diagSecond.fill('');

    // Composite identity and mapped two-column reference; partial files or a
    // missing reference component must not silently run a reduced diagnosis.
    await countsFile('old','组合上期.csv','site,id,grp\nN,001,north\nS,001,south\n');
    await countsFile('new','组合本期.csv','id,grp,site\n001,south,S\n');
    await countsKey.fill('grp');
    await diagKey.fill('site');
    await diagSecond.fill('id');
    await withChild.check();
    await diagRun.click();
    assert.match(await diagStatus.innerText(), /请选择两期关联 CSV/);
    const childFile = (side, name, content) => page.locator('#diagnosis-' + side + '-file').setInputFiles({
      name, mimeType:'text/csv', buffer:Buffer.from(content)
    });
    await childFile('old','明细上期.csv','order,part,site_ref,id_ref\nQ,1,N,001\nQ,2,S,001\n');
    await childFile('new','明细本期.csv','id_ref,part,site_ref,order\n001,1,N,Q\n001,2,S,Q\n');
    await page.locator('#diagnosis-child-key-columns option[value="order"]').waitFor({state:'attached'});
    await page.locator('#diagnosis-child-key').fill('order');
    await page.locator('#diagnosis-child-second').fill('part');
    await page.locator('#diagnosis-reference').fill('site_ref');
    await diagRun.click();
    assert.match(await diagStatus.innerText(), /完整选择引用主表编号列/);
    await page.locator('#diagnosis-reference-second').fill('id_ref');
    await diagRun.click();
    const compositeDiag = (await diagReport()).report;
    assert.deepEqual(compositeDiag.key_columns,['site','id']);
    assert.deepEqual(compositeDiag.reference_columns,['site_ref','id_ref']);
    assert.deepEqual(compositeDiag.missing[0].key,['N','001']);
    assert.deepEqual(compositeDiag.missing[0].affected_keys,[['Q','1']]);
    await childFile('new','关联损坏.csv','order,part,site_ref,id_ref\n"未闭合');
    await diagStatus.getByText(/关联损坏.csv.*引号没有闭合/).waitFor();
    assert.ok(await diagResult.isHidden());
    assert.ok(await diagDownload.isDisabled());
    await diagRun.click();
    assert.match(await diagStatus.innerText(), /关联损坏.csv/);

    // A bounded screen is only a preview. All missing rows remain in the JSON.
    await withChild.uncheck();
    await diagSecond.fill('');
    await countsFile('old','许多记录.csv','id,grp\n'+Array.from({length:25},(_,i)=>'A'+i+',one').join('\n'));
    await countsFile('new','仅表头.csv','id,grp\n');
    await page.locator('#diagnosis-panel').waitFor();
    await diagKey.fill('id');
    await diagRun.click();
    assert.equal(await page.locator('#diagnosis-missing li').count(),20);
    assert.match(await page.locator('#diagnosis-missing .note').innerText(), /全部 25 项/);
    assert.equal((await diagReport()).report.missing.length,25);
    assert.ok(await fits(), 'diagnosis preview overflows on mobile');
    await btn('运行门店样例').click();
    assert.ok(await diagResult.isHidden());
    assert.ok(await diagDownload.isDisabled());
    assert.ok(await countsResult.isVisible());
    assert.deepEqual(unexpected,[]);
    await context.close();
    console.log((offline ? 'Offline HTML' : 'HTTP site') + ': demo, reverse, custom CSV, duplicate evidence, two-table fixtures, composite-key correction, downloads, composite store counts, group-count thresholds, incomplete inputs, bounded results and cross-version diagnoses passed');
  }
  assert.deepEqual(errors, []);
} finally {
  try { await browser?.close(); } finally { await new Promise(resolve => server.close(resolve)); }
}
