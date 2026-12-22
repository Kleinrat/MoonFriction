"""Verify four complete pinned airport files, without trimming or rewriting their rows."""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import subprocess

import holdout
from benchmark_lineage import load
from test_lineage_external import CLI, compare, signature


def verify(cache, download, cli, native=None):
    cache.mkdir(parents=True,exist_ok=True)
    sources=holdout.locked((holdout.HERE/'sources.json').read_bytes(),holdout.SOURCES)
    with tempfile.TemporaryDirectory(prefix='mf-field-airports-') as tmp:
        root=Path(tmp)
        plan=root/'plan.json'
        shutil.copyfile(holdout.CASE/'plan.json',plan)
        db=sqlite3.connect(str(root/'independent.db'))
        pins={}
        try:
            for side,day in [('before','2026-11-26'),('after','2026-11-27')]:
                pin,=[s for s in sources if s['utc'][:10]==day]
                pins[day]=pin
                for table,cols in [('airports','id,ident,type'),('runways','id,airport_ref,airport_ident,closed')]:
                    raw=holdout.raw(cache,download,pin,table)
                    name=side+'_'+table
                    shutil.copyfile(raw,root/(name+'.csv'))
                    load(db,root,name,cols)
                    db.execute('CREATE UNIQUE INDEX idx_'+name+' ON '+name+'(id)')
                    (root/(name+'.csv')).rename(root/(side+'-'+table+'.csv'))
            paths=list(db.execute('''SELECT a.id,r.id,b.type,a.type,s.closed,r.closed,
                b.lo,b.hi,a.lo,a.hi,s.lo,s.hi,r.lo,r.hi FROM after_airports a
                JOIN before_airports b ON b.id=a.id JOIN after_runways r ON r.airport_ref=a.id
                JOIN before_runways s ON s.id=r.id AND s.airport_ref=b.id
                WHERE a.type<>b.type ORDER BY a.id,r.id'''))
            mismatch=db.execute('''SELECT COUNT(*) FROM after_runways r LEFT JOIN after_airports a
                ON a.id=r.airport_ref WHERE a.id IS NULL OR r.airport_ident<>a.ident''').fetchone()[0]
            changed=list(db.execute('''SELECT a.id FROM before_airports b JOIN after_airports a
                ON a.id=b.id WHERE b.type<>a.type ORDER BY a.id'''))
        finally:
            db.close()
        report=compare(plan,0,cli,check_oracle=False)
        if native:
            run = subprocess.run([native, 'csv', 'lineage', plan], capture_output=True, timeout=120)
            if run.returncode:
                raise RuntimeError((run.returncode,run.stderr[:500]))
            observed_native = json.loads(run.stdout)
            if not observed_native['complete'] or not observed_native['ok'] or (
                    signature(observed_native['report']) != signature(report)):
                raise ValueError("The standalone result disagrees with the full airport replay")
            # Compare the native paths and physical source lines directly with SQL below.
            report = observed_native['report']
        cells=report['cells']
        def spans(c):
            return c['record']['old_lines']+c['record']['new_lines']
        observed=[]
        roots=[]
        for r in report['roots']:
            a=cells[r['cell']]
            if a['field']=='type' and r['changed']:
                roots.append(tuple(a['record']['key']))
            for e in r['affected']:
                b=cells[e['target']]
                assert (a['field'],b['field'],e['kind'],e['hops'])==('type','closed','potential_downstream',1)
                assert e['path'][1]==dict(mapping_index=1,stable_reference=True,cell=e['target'])
                observed.append((a['record']['key'][0],b['record']['key'][0],a['before'],a['after'],
                                 b['before'],b['after'],*spans(a),*spans(b)))
        assert sorted(roots)==changed and sorted(observed)==paths and len(paths)==5
        copies = report['mappings'][0]
        assert (len(copies['mismatches']) if native else copies['mismatch_count']) == mismatch == 0
        return dict(pins=pins,changed_airports=[x[0] for x in changed],matched=report['mappings'][0]['current_links'],
                    copy_mismatches=mismatch,paths=paths,checks=['MoonBit projected','external','Python csv + SQLite'] + (['standalone'] if native else []))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--cache',type=Path,default=Path('work/airports'))
    ap.add_argument('--download',action='store_true')
    ap.add_argument('--cli',type=Path,default=CLI)
    ap.add_argument('--native',type=Path,help='Check the same input with the standalone program')
    args=ap.parse_args()
    print(json.dumps(verify(args.cache,args.download,args.cli.resolve(),args.native),indent=2))
