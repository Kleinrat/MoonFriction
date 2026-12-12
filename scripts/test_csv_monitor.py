"""Offline reference checks for stable keys, robust baselines and re-delivery."""
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(plan, status, *options):
    proc = subprocess.run(["node", str(ROOT/"scripts/cli.mjs"), "csv", "monitor", str(plan), *map(str, options)],
                          capture_output=True, encoding="utf8", timeout=45)
    assert proc.returncode == status, (proc.returncode, status, proc.stdout[:200], proc.stderr[:500])
    result = json.loads(proc.stderr if status == 2 else proc.stdout)
    assert result["complete"] == (status != 2) and result["ok"] == (status == 0)
    return result


def number_plan(work, days, cycle="all"):
    snapshots = []
    for offset, rev, count, period in days:
        file = work / f"{count}.csv"
        with file.open('w', newline='', encoding='utf-8') as out:
            w = csv.writer(out)
            w.writerow(["id", "shop"])
            w.writerows((i, 'north') for i in range(count))
        day = (date(2026, 12, 1) + timedelta(days=offset)).isoformat()
        snapshots.append(dict(date=day, revision=rev, files={"daily":file.name}))
        if cycle == "business":
            snapshots[-1]["period"] = period
    return dict(tables=[dict(name="daily",keys=["id"])],relationships=[],groups=["shop"],
                cycle=cycle, identity="rotating",window=4,min_history=3,min_drop=1,
                mad_multiplier=3, snapshots=snapshots)


def check():
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)/"复验 space"
        shutil.copytree(ROOT/"examples/csv-monitor",work)
        path = work/"plan.json"
        log = work/"receipts"
        config=json.loads(path.read_bytes())
        def save(p):
            path.write_text(json.dumps(p), encoding="utf-8")
        frames=config["snapshots"]
        for length, expected in [(4,1),(5,1),(6,0),(8,1),(9,0)]:
            save({**config,"snapshots":frames[:length]})
            check=run(path,expected,"--history",log)
            assert len(list(log.glob('delivery-*.json')))==length
        assert check == run(path,0,"--history",log)
        events=check["timeline"]
        assert [e["status"] for e in events] == ["warming_up"]*3+[
            "alert","partial_recovery","recovered","normal","recurring","recovered"]
        assert check["flagged_deliveries"]==3 and not check["open_periods"]
        assert len(events[3]["missing_sequences"])==1 and events[3]["missing_sequences"][0]["count"]==2
        assert events[3]["missing"][0]["old_lines"]==[3,4]
        assert len(events[3]["affected"])==2
        assert sorted([(a["target"]["table"],a["hops"]) for r in events[3]["affected"]
                       for a in r["affected"]])==[("orders",1)]*2+[("parcels",2)]*2
        assert [m["key"] for m in events[4]["missing"]]==[["north","003"]]
        assert events[4]["baseline"]==events[3]["baseline"]==events[5]["baseline"]
        assert events[7]["rows"]==5 and not events[7]["volume"]["drops"] and len(events[7]["missing"])==2
        assert events[7]["recurring"][0]["previous"]=="2026-12-04#0"
        assert events[8]["baseline"]==events[7]["baseline"]
        run(path,1,"--fail-on-history")
        log_files=sorted(log.glob('delivery-*.json'))
        stamps=[p.read_bytes() for p in log_files]
        prev=None
        for content in stamps:
            assert json.loads(content)["previous"]==prev
            prev=hashlib.sha256(content).hexdigest()
        assert check["history_sha256"]==prev
        save(dict(reversed(list(config.items()))))
        assert run(path,0,"--history",log,"--expect-history",prev)==check
        run(path,2,"--history",log,"--expect-history","f"*64)
        run(path,2,"--expect-history",prev)
        target=work/"complete.csv"
        raw=target.read_bytes()
        target.write_bytes(raw.replace(b'other',b'another'))
        assert 'History mismatch' in run(path,2,'--history',log)['message']
        target.write_bytes(raw)
        save({**config,"snapshots":frames[:-1]})
        run(path,2,'--history',log)
        assert [p.read_bytes() for p in log_files]==stamps
        for change in [dict(date="2026-02-30"),dict(revision=2),
                       dict(files={**frames[0]["files"],"orders":"../orders.csv"}),dict(typo=True)]:
            save({**config,"snapshots":[{**frames[0],**change}]})
            run(path,2)
        save({**config,"snapshots":[*frames[:2],frames[0]]})
        run(path,2)
        save({**config,"snapshots":[{**frames[0],"files":{**frames[0]["files"],"products":"bad.csv"}}]})
        (work/'bad.csv').write_text('region,id\nx,1\nx,1\n',encoding='utf8')
        conflict=run(path,1)
        assert conflict['timeline'][0]['tables'][0]['conflicts'][0]['key']==['x','1']
        # A failed link may disappear from plain trace when the source is
        # absent, duplicated or nulled. Keep it open until it really resolves.
        child_policy={**config,"tables":config["tables"][:2],"relationships":config["relationships"][:1]}
        for rows,reason in [("","child_absent"),("A,north,\n","empty"),("A,north,009\nA,north,009\n","duplicate_child")]:
            attempts=[]
            for i,links in enumerate(["A,north,001\n","A,north,009\n",rows,"A,north,009\n","A,north,001\n"]):
                file=f"link{i}.csv"
                (work/file).write_text("order,region,sku\n"+links,encoding="utf8")
                attempts.append(dict(date="2026-12-01" if i==0 else "2026-12-02",revision=max(0,i-1),
                                     files=dict(products="complete.csv",orders=file)))
            save({**child_policy,"snapshots":attempts[:3]})
            lingering=run(path,1)['timeline'][-1]
            assert lingering['unverified_references'][0]['reason']==reason and not lingering['resolved']
            save({**child_policy,"snapshots":attempts})
            result=run(path,0)['timeline']
            assert not result[-2]['recurring'] and result[-1]['status']=='recovered'
        # An accepted original followed by a same-day correction must retain
        # the full earlier window, including the oldest displaced peer.
        values=[100,105,98,103,100,76]
        save(number_plan(work,[(min(i,4),int(i==5),n,'') for i,n in enumerate(values)]))
        result=run(path,1)['timeline']
        sample=values[:4]
        m=statistics.median(sample)
        mad=statistics.median(abs(n-m) for n in sample)
        score=result[-1]['volume']['total']
        assert score['median']==m and score['mad']==mad and score['alert']
        assert result[-2]['baseline']==result[-1]['baseline'] and len(result[-1]['baseline'])==4
        for cycle in ['business','weekday']:
            days=[(7*i+d,0,n,label) for i in range(4) for d,n,label in (
                (0,10 if i!=3 else 1,'working'),(1,1,'short'))]
            save(number_plan(work,days,cycle))
            series=run(path,1)
            assert len(series['open_periods'])==1
            assert series['timeline'][-1]['status']=='normal'
            assert series['timeline'][-2]['volume']['total']['median']==10
            assert series['timeline'][-1]['volume']['total']['median']==1
            save(number_plan(work,days+[(28,0,10,'working')],cycle))
            assert run(path,0)['timeline'][-1]['status']=='recovered'
        print(json.dumps(dict(oracle='Python statistics, file and receipt digests, known keys and graph',
                              deliveries=9,alerts=3,cycles=['all','business','weekday'],passed=True)))


if __name__ == '__main__':
    check()
