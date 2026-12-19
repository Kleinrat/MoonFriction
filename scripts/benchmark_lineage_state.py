"""Measure a correction to the price of one product without changing any orders."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tempfile
from benchmark_delivery_scale import measured, sha
from benchmark_lineage import generate, compare
from test_lineage_external import CLI, signature


def bench(n):
    with tempfile.TemporaryDirectory(prefix='mf-revise-') as tmp:
        folder=Path(tmp)
        generate(folder,n)
        scratch=folder/'scratch'
        scratch.mkdir()
        costs={}
        def trial(name, *extra):
            result,cost=measured(folder,CLI,['lineage','plan.json',*extra],1,scratch,3600)
            report=result['report']
            if 'checkpoint' in report:
                state=report['checkpoint']
                cost.update({k:v for k,v in state.items() if k!='receipt'})
                cost['state_bytes']=sum(x.stat().st_size for x in (folder/'index').iterdir())
            costs[name]=cost
            return report
        opts=['--state-dir','index']
        built=trial('build',*opts)
        idle=trial('same',*opts)
        assert signature(idle)==signature(built) and idle['checkpoint']['parsed_rows']==0
        before=sha(folder/'today.csv')
        new=(folder/'today.csv')
        new.write_bytes(new.read_bytes().replace(b',15',b',17'))
        manifest=folder/'trusted.json'
        manifest.write_bytes(json.dumps(dict(base=idle['checkpoint']['receipt'],
                                           files=[[new.name,sha(new)]])).encode())
        listed=trial('listed',*opts,'--changes',manifest.name,'--expect-changes',sha(manifest))
        assert listed['checkpoint']['verified_files']==1
        full=trial('fresh')
        assert signature(full)==signature(listed) and signature(full)!=signature(built)
        actual=compare(folder,full)
        new.write_bytes(new.read_bytes().replace(b',17',b',15'))
        checked=trial('checked',*opts)
        assert signature(checked)==signature(built) and checked['checkpoint']['root']==built['checkpoint']['root']
        for out in [listed,checked]:
            c=out['checkpoint']
            assert c['edited_slots']==c['dirty_keys']==1 and c['parsed_rows']==2
            assert c['rechecked_keys']==1+actual['stale'] and c['revision']>1
        return dict(**actual,measurements=costs,memory_mib=16,max_old_space_mib=256,
                    machine=platform.system()+' '+platform.machine(),
                    node=subprocess.check_output(['node','--version'],text=True).strip(),
                    files={p.name:sha(p) for p in sorted(folder.glob('*.csv'))},
                    original=before,corrected=json.loads(manifest.read_bytes())['files'][0][1],
                    verified=hashlib.sha256(json.dumps(signature(full),sort_keys=True).encode()).hexdigest())


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--sizes',type=int,nargs='+',default=[20000])
    for n in ap.parse_args().sizes:
        print(json.dumps(bench(n)),flush=True)
