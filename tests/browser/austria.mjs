import assert from 'node:assert/strict';
import {launch} from './engine.mjs';
import {createServer} from 'node:http';
import {readFile, readdir} from 'node:fs/promises';
import {parseArgs} from 'node:util';
import {basename, extname, join} from 'node:path';

const types = {'.js':'text/javascript','.mjs':'text/javascript','.wasm':'application/wasm','.html':'text/html'};
const root = 'work/trial/austria';
const {values:{cache}} = parseArgs({options:{cache:{type:'string', default:process.env.MF_AUSTRIA_CACHE}}});
assert.equal((await readdir(root)).some(name => /\.csv(\.gz)?$/.test(name)),false);
const urls = ['3b7588c3890b28942c9bb96a422024d0ff0cf14d','dc0bf9bf4a1558b40d004c3418e5fdc186fa4b65']
  .map(commit => 'https://raw.githubusercontent.com/martj42/international_results/' + commit + '/results.csv');
const server = createServer(async (req,res) => {
  const name = basename(new URL(req.url,'http://localhost').pathname) || 'index.html';
  try {
    const data = await readFile(join(root,name));
    res.writeHead(200,{'Content-Type':types[extname(name)] ?? 'application/octet-stream'}).end(data);
  } catch {res.writeHead(404).end();}
});
await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
let browser;
try {
  browser = await launch();
  const page = await browser.newPage({viewport:{width:390,height:844}});
  page.setDefaultTimeout(90000);
  const url = 'http://127.0.0.1:' + server.address().port;
  let offline = false;
  let interrupted = false;
  const requested = [];
  await page.route('https://raw.githubusercontent.com/**', async route => {
    const source = route.request().url();
    requested.push(source);
    if (offline || !urls.includes(source)) return route.abort();
    if (!cache) return route.continue();
    if (!interrupted && source === urls[0]) {
      interrupted = true;
      return route.fulfill({status:503, headers:{'access-control-allow-origin':'*'}});
    }
    return route.fulfill({path:join(cache, source === urls[0] ? 'before.csv' : 'after.csv'),
                          headers:{'access-control-allow-origin':'*'}});
  });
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
  assert.deepEqual([...new Set(requested)].sort(), [...urls].sort());
  if (cache) {
    assert.equal(interrupted, true);
    assert.deepEqual(requested.slice().sort(), [...urls, urls[0]].sort());
  }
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
  assert.deepEqual(result.totals,[41865,41876]);
  assert.deepEqual(result.snapshots.map(s => s.sha256), [
    '6606b64c578f28ef9021e015f22f95d208ca6bd1ed8188e67800a66f779d379e',
    '55bd5baad48e5a96e873f82ce1a89f791bc4687d6dab2991ef2b9c3bd3851a75']);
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
  offline = true;
  const run = page.getByRole('button',{name:'运行复验'});
  await run.click();
  await page.getByText(/复验失败.*检查网络/).waitFor();
  assert.equal(await page.locator('#result').isHidden(),true);
  await page.locator('#local summary').click();
  const wrong = cache ? join(cache,'after.csv') :
    {name:'truncated.csv', mimeType:'text/csv', buffer:Buffer.from('truncated')};
  await page.locator('#before').setInputFiles(wrong);
  await run.click();
  await page.getByText(/复验失败.*同时选择/).waitFor();
  await page.locator('#after').setInputFiles(wrong);
  await run.click();
  await page.getByText(/复验失败.*SHA-256/).waitFor();
  assert.equal(await page.locator('#result').isHidden(),true);
  if (cache) {
    const network = requested.length;
    await page.locator('#before').setInputFiles(join(cache,'before.csv'));
    await run.click();
    await page.getByText(/复验通过/).waitFor();
    assert.equal(await page.locator('#games tr').count(),11);
    assert.equal(requested.length,network);
  }
  console.log('Real upstream correction: 11 added matches; four groups; SQLite agrees; mismatched snapshot rejected.');
} finally {
  if (browser) await browser.close();
  server.close();
}
