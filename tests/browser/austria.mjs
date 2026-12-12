import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {basename, extname, join} from 'node:path';

const types = {'.js':'text/javascript','.mjs':'text/javascript','.wasm':'application/wasm','.html':'text/html'};
const root = 'work/trial/austria';
let corrupt = false;
const server = createServer(async (req,res) => {
  const name = basename(new URL(req.url,'http://localhost').pathname) || 'index.html';
  try {
    const data = await readFile(join(root,corrupt && name === 'before.csv.gz' ? 'after.csv.gz' : name));
    res.writeHead(200,{'Content-Type':types[extname(name)] ?? 'application/octet-stream'}).end(data);
  } catch {res.writeHead(404).end();}
});
await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
let browser;
try {
  browser = await chromium.launch({channel:'chrome'});
  const page = await browser.newPage({viewport:{width:390,height:844}});
  page.setDefaultTimeout(90000);
  const url = 'http://127.0.0.1:' + server.address().port;
  let releaseScript;
  const scriptGate = new Promise(resolve => { releaseScript = resolve; });
  await page.route('**/page.js', async route => {
    await scriptGate;
    await route.continue();
  });
  await page.goto(url, {waitUntil:'commit'});
  try {
    await page.locator('#run').waitFor();
    assert.equal(await page.locator('#run').isDisabled(),true);
    assert.match(await page.locator('#status').innerText(),/正在加载/);
  } finally {
    releaseScript();
  }
  await page.getByRole('button',{name:'运行复验'}).click();
  await page.locator('#status').filter({hasText:/复验通过|复验失败/}).waitFor();
  assert.match(await page.locator('#status').innerText(),/^复验通过/);
  assert.equal(await page.locator('#games tr').count(),11);
  assert.equal(await page.locator('#venues tr').count(),4);
  assert.match(await page.locator('#total').innerText(),/41,865 → 41,876/);
  assert.match(await page.locator('#venues').innerText(),/Stockholm\s+81\s+86\s+\+5/);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),true);
  const downloaded = page.waitForEvent('download');
  await page.getByRole('button',{name:'下载本次结果 JSON'}).click();
  const file = join(root,'verified.json');
  await (await downloaded).saveAs(file);
  const result = JSON.parse(await readFile(file,'utf8'));
  assert.deepEqual(result.alerts,[0,4,0]);
  assert.equal(result.groups.length,4);
  assert.equal(result.conflicts.length,2);
  const diagnosis = result.diagnosisAgainstCorrected;
  assert.equal(diagnosis.missing.length,11);
  assert.equal(diagnosis.conflicts.length,2);
  assert.deepEqual(diagnosis.missing.map(r => [r.key, r.old_lines]), result.games.map(g => [g.key, g.lines]));
  assert.equal(diagnosis.impact, null);
  await page.locator('#result summary').click();
  await page.getByText(/逐场核对了地点和更正版行号/).waitFor();
  corrupt = true;
  await page.getByRole('button',{name:'运行复验'}).click();
  await page.getByText(/复验失败.*SHA-256/).waitFor();
  assert.equal(await page.locator('#result').isHidden(),true);
  console.log('Real upstream correction: 11 added matches; four groups; SQLite agrees; mismatched snapshot rejected.');
} finally {
  if (browser) await browser.close();
  server.close();
}
