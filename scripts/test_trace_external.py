"""External trace checks against the independent Python tuple/BFS oracle and RAM trace."""
import csv
import json
from collections import Counter
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

from test_csv_trace import EXAMPLE, ROOT, oracle, replay, run as ram_run

CLI = ROOT / "scripts/cli.mjs"


def disk_run(cli, plan, code, extra=(), memory=4):
    with tempfile.TemporaryDirectory(prefix="trace-spill-") as temp:
        proc = subprocess.run(
            ["node", str(cli), "csv", "trace", str(plan), "--external",
             "--memory-mib", str(memory), "--temp-dir", temp, *extra],
            capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert not list(Path(temp).iterdir()), "leaked scratch database"
        assert proc.returncode == code, (proc.returncode, code, proc.stdout[:1000], proc.stderr)
        try:
            payload = json.loads(proc.stderr if code == 2 else proc.stdout)
        except json.JSONDecodeError as e:
            raise AssertionError((proc.stdout, proc.stderr)) from e
        assert payload["complete"] == (code != 2)
        assert payload["ok"] == (code == 0)
        if code == 2:
            return payload
        return payload["report"]


def checked(cli, plan, code):
    external = disk_run(cli, plan, code)
    if code == 2:
        return external
    ram = ram_run(cli, plan, code)
    oracle(plan, ram)
    assert external["roots_count"] == len(ram["roots"])
    assert external["affected_count"] == sum(len(r["affected"]) for r in ram["roots"])
    if not external["examples_truncated"]:
        oracle(plan, external)
        for r in external["roots"]:
            assert r["affected_count"] == len(r["affected"])
            assert r["direct_count"] == sum(a["hops"] == 1 for a in r["affected"])
            assert r["potential_count"] == r["affected_count"] - r["direct_count"]
    for a, b in zip(external["tables"], ram["tables"]):
        assert a["conflict_count"] == len(b["conflicts"])
        for name in ("added", "removed", "retained", "old_rows", "new_rows",
                     "direct_affected_rows", "potential_affected_rows"):
            assert a[name] == b[name], (a, b)
        if not external["examples_truncated"]:
            conflicts = [{k:v for k,v in c.items() if k not in ("old_count","new_count")} for c in a["conflicts"]]
            assert sorted(conflicts, key=str) == sorted(b["conflicts"], key=str)
    for a,b in zip(external["relationships"], ram["relationships"]):
        assert a["finding_count"] == len(b["findings"])
        assert a["finding_counts"] == Counter(f["reason"] for f in b["findings"])
        for name in ("current_matched_links", "excluded_conflicted_links"):
            assert a[name] == b[name], (a,b)
        if not external["examples_truncated"]:
            assert sorted(a["findings"], key=lambda x: x["key"]) == sorted(b["findings"], key=lambda x: x["key"])
    return external


def write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as dest:
        csv.writer(dest).writerows(rows)


def random_cases(work):
    rng = random.Random(918)
    ids = [('a','0'), ('a','00'), ('a,b','1'), ('a\nb','x'), ('"','z'), ('foo','bar'),
           ('','blank'), ('a','∅x'), ('a','é')]
    refs = ids + [('missing','x'), ('','')]
    names = ['p','c','d','e']
    rels = [('p','c'),('c','d'),('d','e'),('e','c'),('p','d'),('c','c')]
    tables = []
    for name in names:
        tables.append(dict(name=name,before=name+'-0.csv',after=name+'-1.csv',keys=['region','id']))
    relationships = [dict(parent=a,child=b,references=['r'+str(i),'k'+str(i)])
                     for i,(a,b) in enumerate(rels)]
    plan = work/'plan.json'
    plan.write_text(json.dumps(dict(tables=tables,relationships=relationships)))
    for run in range(12):
        for name in names:
            indices = [i for i,(_,child) in enumerate(rels) if child==name]
            for period in range(2):
                body = []
                for key in ids:
                    if rng.randrange(5)==0:
                        continue
                    row = list(key)
                    for i in indices:
                        row.extend(rng.choice(refs))
                    body.append(row)
                    if rng.randrange(8)==0:
                        body.append(row)
                rng.shuffle(body)
                header = ['region','id']+[col for i in indices for col in ['r'+str(i),'k'+str(i)]]
                write(work/(name+'-'+str(period)+'.csv'),[header,*body])
        checked(CLI,plan,1)
    # Python 3.9's csv reader refuses embedded NUL; check it separately against
    # explicit expectations rather than the tuple-reader oracle.
    nulplan = {"tables":[{"name":"a","before":"nul0.csv","after":"nul1.csv","keys":["id"]}],
               "relationships":[{"parent":"a","child":"a","references":["parent"]}]}
    plan.write_text(json.dumps(nulplan))
    write(work/'nul0.csv',[['id','parent'],['x\0q',''],['x\0r',''],['z','x\0q']])
    write(work/'nul1.csv',[['id','parent'],['x\0r',''],['z','x\0q']])
    nul=disk_run(CLI,plan,1)
    assert nul["roots_count"]==1 and nul["affected_count"]==1
    assert nul["roots"][0]["root"]["key"]==['x\0q']
    assert nul["roots"][0]["affected"][0]["target"]["key"]==['z']
    plan.write_text(json.dumps(dict(tables=tables,relationships=relationships)))
    # Strict validation, plus no roots but unresolved current references.
    write(work/'p-1.csv',[['region','region'],['z','1']])
    disk_run(CLI,plan,2)
    write(work/'p-1.csv',[['region','id'],['z']])
    disk_run(CLI,plan,2)
    write(work/'p-1.csv',[['region','id'],['z','1']])
    disk_run(CLI,plan,2,extra=('--memory-mib','8'))


def bounded(work):
    p = work/'plan.json'
    plan = dict(tables=[
        dict(name='p',before='p0.csv',after='p1.csv',keys=['key']),
        dict(name='c',before='c0.csv',after='c1.csv',keys=['key']),
        dict(name='d',before='d0.csv',after='d1.csv',keys=['key'])],
        relationships=[dict(parent='p',child='c',references=['parent']),
                       dict(parent='c',child='d',references=['parent'])])
    p.write_text(json.dumps(plan))
    write(work/'p0.csv',[['key'],['drop']]+[[str(i)] for i in range(100)]+[['dup']]*101)
    write(work/'p1.csv',[['key'],['dup']]*1+[['dup']]*101)
    for side in (0,1):
        write(work/f'c{side}.csv',[['key','parent']]+[[str(i),'drop'] for i in range(150)])
        write(work/f'd{side}.csv',[['key','parent']]+[[str(i),str(i%150)] for i in range(275)])
    r = checked(CLI,p,1)
    assert r['examples_truncated']
    assert r['roots_count']==101 and r['affected_count']==425
    assert r['tables'][0]['conflict_count']==1
    assert r['tables'][0]['conflicts'][0]['old_count']==101
    assert r['tables'][0]['conflicts'][0]['new_count']==102
    assert len(r['tables'][0]['conflicts'][0]['new_lines'])==20
    assert r['tables'][1]['direct_affected_rows']==150
    assert r['tables'][2]['potential_affected_rows']==275
    assert r['relationships'][0]['finding_count']==150
    assert len(r['relationships'][0]['findings'])==50


def projection_limit(work):
    # One record fits the scanner, but many relationships reuse its large key.
    # The encoded projection limit counts UTF-8 bytes, including repeated keys.
    columns = [f"ref{i}" for i in range(80)]
    table = dict(name="a", before="a.csv", after="a.csv", keys=["id", "kind"])
    rels = [dict(parent="a", child="a", references=["id", col]) for col in columns]
    plan = work / "plan.json"
    plan.write_text(json.dumps(dict(tables=[table], relationships=rels)))
    write(work / "a.csv", [["id", "kind", *columns], ["字"*19000, "x", *(["x"]*80)]])
    assert "references exceed" in disk_run(CLI, plan, 2)["message"]
    report = disk_run(CLI, plan, 0, memory=8)
    assert report["tables"][0]["retained"] == 1
    assert len(report["relationships"]) == 80
    assert all(rel["current_matched_links"] == 1 for rel in report["relationships"])


def deep_chain(work):
    table = dict(name="a", before="a.csv", after="b.csv", keys=["id"])
    plan = work / "plan.json"
    plan.write_text(json.dumps(dict(tables=[table], relationships=[
        dict(parent="a", child="a", references=["parent"])])))
    count = 12000
    for name, start in (("a.csv", 0), ("b.csv", 1)):
        with (work / name).open("w", encoding="utf-8", newline="") as out:
            rows = csv.writer(out)
            rows.writerow(["id", "parent"])
            rows.writerows((i, i-1 if i else "") for i in range(start, count))
    report = disk_run(CLI, plan, 1)
    assert report["roots_count"] == 1 and report["affected_count"] == count-1
    assert report["tables"][0]["direct_affected_rows"] == 1
    assert report["tables"][0]["potential_affected_rows"] == count-2
    assert [event["hops"] for event in report["roots"][0]["affected"]] == list(range(1, 21))
    assert report["examples_truncated"]


if __name__ == '__main__':
    # Reuse existing independent reference scenarios with the external runner.
    import test_csv_trace
    def replay_run(cli, plan, code):
        # The in-memory replay specifically asserts its own traversal/scan caps;
        # test external semantics on long paths independently below.
        config = json.loads(plan.read_text())
        if config["tables"][0]["name"] in ("chain", "wide"):
            return ram_run(cli, plan, code)
        return checked(cli, plan, code)
    test_csv_trace.run = replay_run
    with tempfile.TemporaryDirectory(prefix='trace-external-') as temp:
        base=Path(temp)
        replay(CLI,base/'replay')
        (base/'random').mkdir()
        random_cases(base/'random')
        (base/'bounded').mkdir()
        bounded(base/'bounded')
        (base/'edges').mkdir()
        projection_limit(base/'edges')
        deep_chain(base/'edges')
        chain = base/'replay'/'plan.json'
        chain.write_text(json.dumps({"tables":[{"name":"chain","before":"chain-old.csv",
            "after":"chain-new.csv","keys":["id"]}],"relationships":[{"parent":"chain",
            "child":"chain","references":["parent"]}]}))
        r=disk_run(CLI,chain,1)
        assert r["roots_count"]==1 and r["affected_count"]==499
        assert r["tables"][0]["direct_affected_rows"]==1
        assert r["tables"][0]["potential_affected_rows"]==498
        assert r["roots"][0]["affected"][-1]["hops"]==20
        assert r["examples_truncated"]
    print('external CSV trace: oracle, RAM differential, validation, bounded samples passed')
