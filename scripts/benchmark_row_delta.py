"""End-to-end A/B replay from the same accepted checkpoint, new process per delivery."""
import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from benchmark_delivery_scale import measured, sha

ROOT = Path(__file__).resolve().parents[1]


def exercise(work, size, timeout):
    if not 10000 <= size <= 99000000:
        raise ValueError("Use 10000..99000000 rows")
    cli = ROOT / "scripts/cli.mjs"
    spill = work / "tmp"
    spill.mkdir()
    # Each replacement has a genuinely different key in exactly one record.
    # Other touched records are payload changes, with the same line count.
    # The first record spans two physical lines and is referenced two hops away.
    rates = sorted({0, max(1, size//100000), size//1000, size//10, size})
    for n in rates:
        f = work / f"orders-{n}.csv"
        with f.open("w", encoding="utf-8", newline="") as out:
            out.write('id,group,memo\n')
            for i in range(size):
                key = size+n if not i and n else i
                note = f'rev{n}' if i < n else 'base'
                if not i:
                    note = f'"line one,\n{note}"'
                out.write(f'{key:09d},{i%8},{note}\n')
    (work/'items.csv').write_bytes(b'item,order\nI0,000000000\nI1,000000001\n')
    (work/'packs.csv').write_bytes(b'pack,item\nP0,I0\nP1,I1\n')
    snapshots = []
    plan = dict(tables=[dict(name=k,keys=[v]) for k,v in
                        [('orders','id'),('items','item'),('packs','pack')]],
                relationships=[dict(parent='orders',child='items',references=['order']),
                               dict(parent='items',child='packs',references=['item'])],
                cycle='all',identity='stable',groups=['group'],window=3,min_history=2,
                min_drop=1,mad_multiplier=3,snapshots=snapshots)

    def append(n):
        snapshots.append(dict(date=f"2026-12-{len(snapshots)+1:02d}",revision=0,
                              files=dict(orders=f'orders-{n}.csv',items='items.csv',packs='packs.csv')))
        (work/'plan.json').write_text(json.dumps(plan),encoding='utf-8')

    def invoke(state, status, row):
        data, stats = measured(work, cli, ['monitor','plan.json','--state-dir',state,
                                           *(['--row-delta'] if row else [])],status,spill,timeout)
        progress = data.pop('incremental')
        assert progress['computed_deliveries']==(1 if len(snapshots)>2 else 2)
        stats.update(indexed_files=progress['indexed_files'])
        if row:
            stats['delta']=progress['row_delta']['last']
        print(size,len(snapshots),state,stats['wall_seconds'],stats.get('delta',{}).get('mode',''),
              file=sys.stderr,flush=True)
        return data,stats

    append(0)
    append(0)
    _,build = invoke('delta',0,True)
    shutil.copytree(work/'delta',work/'ordinary')
    results=[]
    for i,n in enumerate(rates):
        append(n)
        # Alternate which engine sees the new file first.
        ab = {}
        for row in ([False, True] if i%2==0 else [True, False]):
            ab[row]=invoke('delta' if row else 'ordinary',int(n>0),row)
        a,ordinary=ab[False]
        b,delta=ab[True]
        assert a==b, (size,n,'full report divergence')
        r=b['timeline'][-1]
        assert r['rows']==size and not r['volume']['drops']
        assert r['counts']['missing']==int(n>0) and r['counts']['affected_pairs']==(2 if n else 0)
        assert r['status']==('normal' if not n else 'alert' if i==1 else 'ongoing'), r['status']
        if n:
            assert r['missing'][0]['key']==['000000000'] and r['missing'][0]['old_lines']==[2,3]
            assert r['affected'][0]['direct_count']==r['affected'][0]['potential_count']==1
        if 0<n<=min(100000,size//10):
            assert delta['delta']['mode']=='sparse' and delta['indexed_files']==0
            assert delta['delta']['changes'][0]['changed_rows']==n
        elif n:
            assert delta['delta']['mode']=='full'
        results.append(dict(changed=n,percent=100*n/size,ordinary=ordinary,row_delta=delta,
                            input_sha256=sha(work/f'orders-{n}.csv'),report_equal=True,
                            report_sha256=hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest()))
    return dict(rows=size,os=platform.system(),machine=platform.machine(),
                node=subprocess.check_output(['node','-v'], text=True).strip(),
                setup=build,measurements=results)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit("Run without -O")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes',type=int,nargs='+',default=[10000])
    parser.add_argument('--timeout',type=int,default=1800)
    args=parser.parse_args()
    for n in args.sizes:
        with tempfile.TemporaryDirectory() as tmp:
            print(json.dumps(exercise(Path(tmp).resolve(),n,args.timeout)),flush=True)
