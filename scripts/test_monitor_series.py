"""Seeded independence check for the history window, decisions and receipt links."""
import csv
import datetime
import hashlib
import json
from pathlib import Path
import random
import statistics
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def compare(work, mode, cycle, rng):
    snapshots=[]
    for i in range(52):
        day=(datetime.date(2026,1,1)+datetime.timedelta(days=i)).isoformat()
        for rev in range(rng.choice([1,1,2,2,3])):
            file=f"{mode}{cycle}{i}_{rev}.csv"
            rows=[[str(k),'NA' if k%2 else 'SEA'] for k in range(rng.choice([0,4,6,7,8,8,10]))]
            if rng.random()<0.35: rows=[[str(k),'NA' if k%2 else 'SEA'] for k in range(8)]
            with (work/file).open('w', newline='',encoding='utf8') as f: csv.writer(f).writerows([['id','grp'],*rows])
            snap=dict(date=day,revision=rev,files=dict(p=file))
            if cycle=='business':snap['period']=['休息','工作','节日'][i%3]
            snapshots.append(snap)
    p=dict(tables=[dict(name='p',keys=['id'])],relationships=[],groups=['grp'],identity=mode,
           snapshots=snapshots,cycle=cycle,window=4,min_history=3,mad_multiplier=2,min_drop=1)
    fname=work/(mode+cycle+'.json')
    fname.write_text(json.dumps(p),encoding='utf8')
    hist=work/(mode+cycle+'-history')
    cmd=['node',str(ROOT/'scripts/cli.mjs'),'csv','monitor',str(fname),'--history',str(hist)]
    def invoke(*extra):
        q=subprocess.run(cmd+list(extra),text=True,capture_output=True,encoding='utf8',timeout=90)
        assert q.returncode!=2,q.stderr
        return q.returncode,json.loads(q.stdout)
    code,result=invoke()
    disk_code,disk=invoke('--external','--memory-mib','1')
    assert disk_code==code and disk['history_sha256']==result['history_sha256']
    assert len(disk['timeline'])==len(result['timeline'])
    for row,peer in zip(disk['timeline'],result['timeline']):
        for key in ('baseline','status','active_count','ok','rows','input_sha256','period','delivery'):
            assert row[key]==peer[key],(key,row['delivery'])
        assert row['volume'].get('total')==peer['volume'].get('total')
        order=lambda entry: json.dumps(entry,sort_keys=True)
        assert sorted(row['volume']['drops'],key=order)==sorted(peer['volume']['drops'],key=order)
        for key in ('opened','resolved','recurring','missing'):
            assert sorted(row[key],key=order)==sorted(peer[key],key=order)
    assert invoke()==(code,result)
    strict,details=invoke('--fail-on-history')
    assert strict==1 and details['timeline']==result['timeline']
    assert len(snapshots)==len(result['timeline'])
    prior=None
    good={}
    bad={}
    count=0
    for num,(frame,t) in enumerate(zip(snapshots,result['timeline']),start=1):
        content=Path(hist,f'delivery-{num:04d}.json').read_bytes()
        receipt=json.loads(content)
        assert receipt['frame']==frame and receipt['previous']==prior
        assert receipt['input_sha256']==[hashlib.sha256((work/frame['files']['p']).read_bytes()).hexdigest()]
        prior=hashlib.sha256(content).hexdigest()
        d=frame['date']
        lane={'business':frame.get('period'),'weekday':'weekday-'+str(datetime.date.fromisoformat(d).isoweekday()),'all':'all'}[cycle]
        history=good.setdefault(lane,{})
        peers=[v for k,v in history.items() if k!=d and v][-4:]
        assert t['baseline']==[v[0] for v in peers]
        with (work/frame['files']['p']).open(encoding='utf8',newline='') as f:
            rows=list(csv.DictReader(f))
        ids={r['id'] for r in rows}
        total=len(rows)
        counts={g:sum(r['grp']==g for r in rows) for g in ['NA','SEA']}
        missing=peers[-1][1]-ids if mode=='stable' and peers else set()
        assert {m['key'][0] for m in t['missing']}==missing
        v=t['volume']
        assert v['ready']==(len(peers)>=3)
        volume_alert=False
        if v['ready']:
            for g in ['NA','SEA',None]:
                values=[peer[2][g] if g else len(peer[1]) for peer in peers]
                median=statistics.median(values)
                mad=statistics.median(abs(n-median) for n in values)
                drop=median-(counts[g] if g else total)
                alert=drop>=1 and drop>2*mad
                volume_alert=volume_alert or alert
                if g: assert alert==any(a['group']==[g] for a in v['drops'])
                else: assert v['total']['alert']==alert and v['total']['mad']==mad and v['total']['median']==median
        bad[lane]=bool(missing or volume_alert)
        count+=int(bad[lane])
        assert t['ok']==(not bad[lane])
        history[d]=None if bad[lane] else (d+'#'+str(frame['revision']),ids,counts)
    assert result['history_sha256']==prior and result['flagged_deliveries']==count
    assert code==int(any(bad.values()))
    return dict(identity=mode,cycle=cycle,observations=len(snapshots),flagged=count)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit("Assertions required. Run without -O")
    rng=random.Random(4073)
    with tempfile.TemporaryDirectory() as folder:
        results=[compare(Path(folder),mode,cycle,rng) for mode in ['stable','rotating']
                 for cycle in ['business','all','weekday']]
        print(json.dumps(dict(cases=results, observations=sum(r['observations'] for r in results),
                              flagged=sum(r['flagged'] for r in results))))
