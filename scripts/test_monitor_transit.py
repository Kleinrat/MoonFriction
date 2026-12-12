"""Replay five pinned station snapshots and one separately labelled omission."""
import argparse
from collections import Counter
import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import statistics
import tempfile
import zipfile
from test_csv_monitor import run

ROOT = Path(__file__).resolve().parents[1]


def replay(directory):
    manifest = json.loads((ROOT/'docs/benchmarks/transit-replay-manifest.json').read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        plan=dict(tables=[dict(name='stations',keys=['stop_id'])],relationships=[],
                  cycle='weekday',identity='rotating',groups=['location_type'],window=4,
                  min_history=3,min_drop=10,mad_multiplier=3,snapshots=[])
        observed=[]
        for item in manifest['samples']:
            stamp=item['sample_date']
            archive=directory/(stamp+'.zip')
            if hashlib.sha256(archive.read_bytes()).hexdigest()!=item['sha256']:
                raise ValueError('Unexpected input hash: '+str(archive))
            with zipfile.ZipFile(archive) as z:
                raw=z.read('stops.txt')
            filename=stamp+'.csv'
            (work/filename).write_bytes(raw)
            day=datetime.strptime(stamp,'%Y%m%d').date().isoformat()
            plan['snapshots'].append(dict(date=day,revision=0,files={'stations':filename}))
            rows=csv.DictReader(io.TextIOWrapper(io.BytesIO(raw),encoding='utf-8-sig',newline=''))
            counts=Counter(row['location_type'] for row in rows)
            observed.append(dict(date=day,rows=sum(counts.values()),by_type=dict(counts),sha256=item['sha256']))
        path=work/'plan.json'
        path.write_text(json.dumps(plan),encoding='utf-8')
        def both():
            ram=run(path,0)
            disk=run(path,0,'--external','--memory-mib',1)
            assert ram['history_sha256']==disk['history_sha256']
            assert ram['flagged_deliveries']==disk['flagged_deliveries']
            assert len(disk['timeline'])==len(ram['timeline'])
            for x,y in zip(ram['timeline'],disk['timeline']):
                for k in ['period','baseline','delivery','rows','input_sha256','volume','active_count','status','causes']:
                    assert x[k]==y[k], (k,x['delivery'])
            state = work / f"state-{len(plan['snapshots'])}"
            path.write_text(json.dumps(dict(plan,snapshots=plan['snapshots'][:4])),encoding='utf-8')
            options = ('--external','--memory-mib',1,'--state-dir',state)
            run(path, int(disk['timeline'][3]['status']=='alert'), *options)
            path.write_text(json.dumps(plan),encoding='utf-8')
            resumed=run(path,0,*options)
            counters=resumed.pop('incremental')
            assert counters['reused_deliveries']==4
            assert counters['computed_deliveries']==len(plan['snapshots'])-4
            assert resumed==disk
            return disk
        normal=both()
        assert len(observed)==5 and not normal['flagged_deliveries']
        assert [r['rows'] for r in normal['timeline']]==[r['rows'] for r in observed]
        frame=plan['snapshots'][3]
        original=work/frame['files']['stations']
        copy=work/'controlled.csv'
        skipped=0
        with original.open(encoding='utf-8-sig',newline='') as f, copy.open('w',encoding='utf-8',newline='') as out:
            reader=csv.DictReader(f)
            writer=csv.DictWriter(out,fieldnames=reader.fieldnames)
            writer.writeheader()
            for row in reader:
                if skipped<50 and row['location_type']=='3':
                    skipped+=1
                else:
                    writer.writerow(row)
        frame['revision']=1
        plan['snapshots'].insert(3,dict(date=frame['date'],revision=0,files={'stations':copy.name}))
        path.write_text(json.dumps(plan),encoding='utf-8')
        controlled=both()
        alert,repair,next_period=controlled['timeline'][3:]
        assert controlled['flagged_deliveries']==1 and skipped==50
        assert [r['status'] for r in (alert,repair,next_period)]==['alert','recovered','normal']
        drop,=alert['volume']['drops']
        baseline=statistics.median(r['by_type']['3'] for r in observed[:3])
        assert drop['group']==['3'] and drop['observed']==observed[3]['by_type']['3']-skipped
        assert drop['median']==baseline and drop['drop']==50
        assert repair['baseline']==alert['baseline']
        assert next_period['baseline'][-1]==repair['delivery']
        return dict(external_and_ram_agree=True,incremental_matches_full=True,
                    controlled_patterns=[i['pattern'] for i in alert['causes']['findings']],source='MBTA archived stops.txt, January 2025',original=observed,
                    original_alerts=normal['flagged_deliveries'],test='controlled omission, not an upstream error',
                    controlled_removed=skipped,day=frame['date'],finding=drop,
                    controlled_status=[r['status'] for r in (alert,repair,next_period)],
                    original_last_status=normal['timeline'][-1]['status'])


if __name__=='__main__':
    if not __debug__:
        raise SystemExit("Assertions required; run without -O")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    print(json.dumps(replay(p.parse_args().directory),indent=2))
