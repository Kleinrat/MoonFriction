"""Compare disk lineage with MoonBit RAM, Python csv, and recursive SQL."""
from collections import Counter
import csv
import json
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

import test_csv_lineage as ram

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'scripts/cli.mjs'


def run(plan, expected, *args, cli=CLI):
    result = subprocess.run(['node', str(cli), 'csv', 'lineage', str(plan), '--external', *map(str,args)],
                            capture_output=True,timeout=90)
    assert result.returncode == expected, (expected,result.returncode,result.stderr[:600],result.stdout[:200])
    if expected == 2:
        assert not result.stdout
        assert not json.loads(result.stderr)['complete']
        return json.loads(result.stderr)['message']
    obj = json.loads(result.stdout)
    assert obj['ok'] == (expected == 0) and obj['complete']
    return obj['report']


def signature(r):
    def cell(i):
        c = r['cells'][i]
        loc = c['record']
        return loc['table'],tuple(loc['key']),c['field'],c.get('before'),c['after'],tuple(loc.get('old_lines',[])),tuple(loc['new_lines'])
    return (
        sorted((t['table'],t['old_rows'],t['new_rows'],t['retained'],t['removed'],t['added'],
                t['direct_affected_rows'],t['potential_affected_rows'],
                sorted((tuple(c['key']),c['reason'],c['old_lines'],c['new_lines']) for c in t['conflicts']))
               for t in r['tables']),
        [(t['current_matched_links'],t['excluded_conflicted_links'],
          sorted(json.dumps(x,sort_keys=True) for x in t['findings'])) for t in r['relationships']],
        [(m['stable_links'],m['current_links'],
          sorted((cell(x['source']),cell(x['target']),x['kind']) for x in m['mismatches'])) for m in r['mappings']],
        sorted((cell(s['cell']),s['changed'],sorted(s['mismatch_mappings']),
                sorted((cell(e['target']),e['hops'],e['kind']) for e in s['affected'])) for s in r['roots'])
    )


def compare(path, code=None, cli=CLI, check_oracle=True):
    if code is None:
        code = subprocess.run(['node',cli,'csv','lineage',path],capture_output=True,timeout=45).returncode
    assert code in (0,1)
    left = ram.run(cli,path,code)
    right = run(path,code,'--memory-mib=1','--max-examples','5000',cli=cli)
    assert not right['examples_truncated']
    assert signature(left)==signature(right), (signature(left),signature(right))
    if check_oracle:
        ram.oracle(path,right)
    return right


def graph(tmp):
    path=tmp/'plan.json'
    t=dict(name='x',before='before.csv',after='after.csv',keys=['key'])
    edges=[dict(parent='x',child='x',references=[col]) for col in ('p','q')]
    maps=[dict(relationship_index=i,source='v',target='v',mode=mode)
          for i,mode in enumerate(('dependency','copy'))]
    path.write_text(json.dumps(dict(tables=[t],relationships=edges,mappings=maps)),encoding='utf-8')
    return path


def write(tmp, lines, new=None):
    for side,rows in [('before',lines),('after',new if new is not None else lines)]:
        with (tmp/(side+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            csv.writer(f).writerows([['key','p','q','v','unused\n列'],*rows])


def exercise(tmp):
    shutil.copytree(ROOT/'examples/csv-lineage',tmp,dirs_exist_ok=True)
    plan=tmp/'plan.json'
    compare(plan,1)
    small=run(plan,1,'--max-examples=0')
    assert small['examples_truncated'] and not small['cells'] and not small['roots']
    assert small['mappings'][0]['mismatch_count']==3
    for args in [('--max-examples','1','--max-examples=0'),('--max-examples','5001'),
                 ('--events','a','--events=b'),('--memory-mib','0'),('--external',)]:
        run(plan,2,*args)
    path=graph(tmp)
    rng=random.Random(15257)
    def rows():
        keys=['α','001','1','a,b','a','ab','💰','A\r\nB','x"','末']
        return [[rng.choice(keys+['']),rng.choice(keys+['']),rng.choice(keys+['']),
                 rng.choice(['','😀','0','001','AB','A','x\r\ny','B']), 'a\nb'] for _ in range(11)]
    for _ in range(25):
        write(tmp,rows(),rows())
        compare(path)
    # Python <3.11 rejects NUL at the CSV layer. Test the two execution
    # modes plus the original expected bytes without using its parser here.
    write(tmp,[['a\0b','','','v\0x',''],['c','','a\0b','v\0x','']],
          [['a\0b','','','v\0y',''],['c','','a\0b','v\0x','']])
    nul=compare(path,1,check_oracle=False)
    assert nul['direct_count']==1 and {c['after'] for c in nul['cells']}=={'v\0x','v\0y'}
    assert any(c['record']['key']==['a\0b'] for c in nul['cells'])
    old = [['A','D','','0','中,\n"'],['B','A','A','0','\r'],['C','A','','0',''],
           ['D','B','C','0',''],['E','E','E','0','']]
    write(tmp,old,[['A','D','','1','x'*63500+'\n']]+old[1:])
    r=compare(path,1)
    assert r['direct_count']==1 and r['roots_count']==2
    out=tmp/'events.jsonl'
    count=run(path,1,'--max-examples=1','--events',out)
    assert count['examples_truncated'] and count['affected_count']==r['affected_count']
    raw=out.read_bytes()
    events=[json.loads(line) for line in raw.splitlines()]
    assert events[0]['format']=='moonfriction.lineage.v1'
    assert events[-1]==dict(type='end',ok=False,records=len(events)-1)
    assert count['events']['lines']==len(events)
    types=Counter(x['type'] for x in events)
    assert types['affected']==r['affected_count'] and types['mismatch']==1 and types['root']==2
    forest={(tuple(x['root']),tuple(x['id'])):x for x in events if x['type']=='affected'}
    for (root, node), edge in forest.items():
        assert node!=root
        previous=tuple(edge['previous'])
        assert (edge['hops']==1 and previous==root) or forest[root,previous]['hops']==edge['hops']-1
    run(path,2,'--events',out)
    assert out.read_bytes()==raw
    assert not list(tmp.glob('.mf-lineage-*'))
    chain=[[str(i),str(i-1) if i else '','','a',''] for i in range(501)]
    write(tmp,chain,[['0','','','b','']]+chain[1:])
    deep=run(path,0,'--max-examples','600','--events',tmp/'chain.jsonl')
    assert deep['examples_truncated'] and deep['affected_count']==500
    assert max(v['hops'] for v in deep['roots'][0]['affected'])==128
    assert len([s for s in (tmp/'chain.jsonl').read_bytes().splitlines() if json.loads(s)['type']=='affected'])==500
    write(tmp,[['one','','','a','']]*120)
    dup=run(path,1,'--events',tmp/'dups.jsonl')
    conflict=dup['tables'][0]['conflicts'][0]
    assert conflict['old_count']==120 and conflict['lines_truncated'] and len(conflict['old_lines'])==20
    assert sum(json.loads(s)['type']=='conflict' for s in (tmp/'dups.jsonl').read_bytes().splitlines())==240
    write(tmp,old)
    for tail in [b'A,,,x,"unterminated',b'A,,,x,"ok"oops',b'A,,,x,\xff',b'A,,,x,9,0',b'A,,,x']:
        (tmp/'after.csv').write_bytes(b'key,p,q,v,other\n'+tail)
        run(path,2,'--events',tmp/'error')
        ram.run(CLI,path,2)
        assert not (tmp/'error').exists()
    # Millions of omitted fields must not count as retained cells.
    cols=[f'c{i}' for i in range(2000)]
    with (tmp/'before.csv').open('w',encoding='utf-8') as f:
        f.write('key,p,q,v,'+','.join(cols)+'\n')
        for i in range(1100):
            f.write(str(i)+',,,x,'+','*1999+'\n')
    shutil.copyfile(tmp/'before.csv',tmp/'after.csv')
    assert compare(path,0,check_oracle=False)['tables'][0]['retained']==1100
    return {'generated_graphs':25,'full_chain':500,'conflict_spans':240,'wide_input_cells':2*1101*2004}


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='mf-field-disk-') as d:
        print(json.dumps(exercise(Path(d))))
