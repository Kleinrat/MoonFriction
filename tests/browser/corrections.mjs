import assert from 'node:assert/strict';
import {launch, simulateOffline} from './engine.mjs';
import {createServer} from 'node:http';
import {readFile, writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const file = resolve(process.argv[2] || 'work/trial/corrections/index.html');
const pageBytes=await readFile(file);
const expected=JSON.parse(await readFile('docs/benchmarks/corrections-0.45.2.json','utf8')).cases;
const server=createServer((req,res)=>res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end(pageBytes));
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const browser=await launch();
try {
  for (const offline of [true,false]) {
    const p = await browser.newPage({viewport:offline?{width:390,height:844}:{width:1366,height:950}});
    p.setDefaultTimeout(20000);
    const errors=[];
    p.on('pageerror',e=>errors.push(e.message.slice(0,180)));
    p.on('console',m=>{ if(m.type()==='error') errors.push(m.text().slice(0,170)); });
    const url=offline?pathToFileURL(file).href:'http://127.0.0.1:'+server.address().port+'/';
    if (simulateOffline(offline)) await p.context().setOffline(true);
    if (offline) await p.route(/^https?:/, route => {
      errors.push('Unexpected network request: ' + route.request().url());
      return route.abort();
    });
    await p.goto(url);
    assert.deepEqual(errors,[]);
    assert.equal(await p.locator('#list button').count(),8);
    assert.match(await p.textContent('#status'),/7 组公开更正和 1 组合成时刻表/);
    async function run(button) {
      const start=Date.now();
      await p.click(button);
      // Each case gets a bounded time to advance. A stalled case
      // includes its name and page errors in the CI log.
      let status;
      for (let i=0;i<=expected.length;i++) {
        status=await p.textContent('#status');
        if (await p.isEnabled('#run')) {
          console.log(button,Date.now()-start,'ms',await p.textContent('#status'));
          return;
        }
        try {
          await p.waitForFunction(last=>!document.getElementById('run').disabled ||
            document.getElementById('status').textContent!==last,status,{polling:100,timeout:30000});
        } catch (cause) {
          throw new Error(JSON.stringify({offline,button,status,errors}),{cause});
        }
      }
      assert.fail('Unexpected progress after final case: '+status);
    }
    await p.locator('#list button').nth(1).click();
    assert.match(await p.textContent('#title'),/合成时刻表/);
    assert.match(await p.textContent('#source'),/历史背景/);
    assert.doesNotMatch(await p.textContent('#source'),/原件|undefined/);
    assert.equal(await p.locator('#source > a').count(),1);
    await run('#one');
    assert.match(await p.textContent('#status'),/1 \/ 8/);
    const [single]=await Promise.all([p.waitForEvent('download'),p.click('#download')]);
    const demo=JSON.parse(await readFile(await single.path()));
    assert.equal(demo.kind,'synthetic');
    assert.equal(demo.cases[0].kind,'synthetic');
    assert.deepEqual(demo.cases[0].comparison.removed.map(r=>r.key),['10','20','30'].map(k=>['SIM-RIVER',k]));
    assert.equal(demo.cases[0].comparison.unchanged,3);
    await p.locator('#list button').first().click();
    assert.equal(await p.locator('#source > a').count(),3);
    await run('#one');
    assert.match(await p.textContent('#status'),/2 \/ 8.*6 次比较/);
    assert.equal(await p.locator('#stage tbody tr').count(),182);
    await run('#run');
    assert.deepEqual(errors,[]);
    assert.match(await p.textContent('#status'),/8 \/ 8.*24/);
    assert.equal(await p.locator('#stage tbody tr').count(),182);
    for (const [index,row] of expected.entries()) {
      await p.locator('#list button').nth(index).click();
      assert.equal(await p.locator('#stage tbody tr').count(),row.comparison.changed.reduce(
        (n,v)=>n+v.fields.length,row.comparison.removed.length+row.comparison.added.length));
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
    }
    await p.locator('#list button').nth(1).click();
    if (process.env.MF_SCREENSHOT) await p.screenshot({path:process.env.MF_SCREENSHOT+(offline?'mobile':'desktop')+'.png'});
    const [download]=await Promise.all([p.waitForEvent('download'),p.click('#download')]);
    const raw=await readFile(await download.path());
    const report=JSON.parse(raw), actual=report.cases;
    assert.equal(report.kind,'mixed');
    assert.equal(actual.filter(a=>a.kind==='retrospective').length,7);
    assert.deepEqual(actual.filter(a=>a.kind==='synthetic').map(a=>a.id),['timetable']);
    assert.equal(actual.length,expected.length);
    for (const [i,a] of actual.entries()) {
      const b=expected[i], r=a.comparison;
      for (const k of ['added','removed','changed']) r[k].sort((x,y)=>JSON.stringify(x.key)<JSON.stringify(y.key)?-1:1);
      for (const x of r.changed) x.fields.sort((x,y)=>x.field<y.field?-1:1);
      assert.equal(a.id,b.id);
      assert.equal(a.kind,b.kind);
      assert.equal(a.metadata.license,b.license);
      if (a.id === 'transit') {
        assert.match(a.metadata.license,/Trainline EU Stations/);
        assert(a.metadata.license.includes('https://opendatacommons.org/licenses/odbl/1-0/'));
        assert(a.metadata.license.includes('/examples/corrections/transit'));
      }
      assert.deepEqual(a.verified,['forward','reverse','corrected_control']);
      assert.deepEqual(a.projected_sha256,[b.before_sha256,b.after_sha256]);
      assert.deepEqual(r,b.comparison,a.id);
    }
    if (!offline && !process.argv[2]) await writeFile('work/trial/corrections/verified.json',raw);
    assert.deepEqual(errors,[]);
    await p.close();
    console.log(offline?'Offline mobile':'HTTP desktop','8 cases, 24 comparisons, all downloaded fields and lines match CLI');
  }
} finally {
  await browser.close();
  server.close();
}
