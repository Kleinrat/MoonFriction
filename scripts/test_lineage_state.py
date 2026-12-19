"""Each edit is checked against a fresh scan and a separately parsed recursive SQL closure."""
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess
import tempfile
import test_csv_lineage as reference
from test_lineage_external import CLI, ROOT, graph, run, signature, write


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def root(plan):
    files = {Path(t[k]).as_posix() for t in json.loads(plan.read_bytes())['tables'] for k in ['before','after']}
    nodes = [sha(f'mfd1/leaf/{sha((plan.parent/name).read_bytes())}/{name}'.encode())
             for name in sorted(files,key=str.encode)]
    depth = 1
    while True:
        nodes = [sha(f'mfd1/node/{depth}/{i//16}/{"".join(nodes[i:i+16])}'.encode())
                 for i in range(0,len(nodes),16)]
        if len(nodes)==1:
            return nodes[0]
        depth += 1


def verify(plan, state, *extra):
    code = subprocess.run(['node',str(CLI),'csv','lineage',str(plan)],capture_output=True,timeout=20).returncode
    assert code in (0,1)
    full = run(plan,code,'--max-examples=5000')
    result = run(plan,code,'--max-examples=5000','--state-dir',state,*extra)
    assert not result['examples_truncated'] and not full['examples_truncated']
    assert signature(result)==signature(full), (signature(result), signature(full))
    for k in ['direct_count','potential_count','affected_count','roots_count']:
        assert result[k]==full[k]
    reference.oracle(plan,result)
    assert result['checkpoint']['root']==root(plan)
    return result['checkpoint']


def change(path, base, files):
    path.write_bytes(json.dumps(dict(base=base,files=files),ensure_ascii=False).encode())
    return ['--changes',path,'--expect-changes',sha(path.read_bytes())]


def test_restore(folder):
    shutil.copytree(ROOT/'examples/csv-lineage',folder,dirs_exist_ok=True)
    plan=folder/'plan.json'
    state=folder/'state'
    opts=['--state-dir',state]
    rejected=lambda *extra:run(plan,2,*opts,*extra)
    c=folder/'new-catalog.csv'
    out=folder/'events.jsonl'
    a=verify(plan,state,'--events',out)
    assert a['mode']=='build' and a['revision']==1 and a['files']==6
    assert json.loads(out.read_text(encoding='utf-8').splitlines()[-1])['type']=='end'
    assert 'already exists' in rejected('--events',out)
    assert 'outside' in rejected('--events',state/'last.jsonl')
    assert 'Checkpoint policy' in rejected('--memory-mib','1')
    b=verify(plan,state)
    assert b['receipt']==a['receipt'] and b['mode']=='reuse' and b['parsed_rows']==0 and b['reused_pairs']>0
    data=c.read_bytes()
    c.write_bytes(b'sku,"unclosed\r\n')
    assert c.name in rejected()
    c.write_bytes(data)
    assert verify(plan,state)['receipt']==a['receipt']
    # Control writer lock is held for the entire edit. A competing update must fail.
    control=sqlite3.connect(str(state/'state-control.sqlite'))
    try:
        control.execute('BEGIN IMMEDIATE')
        assert 'locked' in rejected().lower()
    finally:
        control.close()
    stamp=c.stat()
    c.write_bytes(data.replace(b'12.00',b'10.00'))
    os.utime(c,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
    delta=folder/'changes.json'
    files=[[c.name,sha(c.read_bytes())]]
    for entries in [files*2,[['other','0'*64]],[[c.name,'0'*64]],[[c.name,'z'*64]]]:
        rejected(*change(delta,a['receipt'],entries))
    args=change(delta,a['receipt'],files)
    assert 'SHA-256' in rejected(*args[:-1],'0'*64)
    args=change(delta,a['receipt'],files)
    bad=delta.read_bytes().replace(b'{',b'{"base":"bad",')
    delta.write_bytes(bad)
    assert 'Duplicate JSON' in rejected(*args[:-1],sha(bad))
    args=change(delta,a['receipt'],files)
    d=verify(plan,state,*args)
    assert d['coverage']=='trusted-list' and d['verified_files']==1 and d['mode']=='update'
    assert d['edited_slots']==d['dirty_keys']==1 and d['parsed_rows']==3
    assert 'base receipt' in rejected(*args)
    e=verify(plan,state)
    assert e['mode']=='reuse' and e['coverage']=='full' and e['receipt']==d['receipt']
    # A dishonest omission is visible as partial coverage. A full recheck repairs it.
    c.write_bytes(data)
    os.utime(c,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
    partial=run(plan,1,*opts,*change(delta,d['receipt'],[]))['checkpoint']
    assert partial['coverage']=='trusted-list' and partial['verified_files']==0 and partial['root']==d['root']
    f=verify(plan,state)
    assert f['revision']==3 and f['root']==a['root'] and f['receipt']!=a['receipt']
    # Same-length note change in an unprojected field has no graph work.
    c.write_bytes(data.replace(b'Book',b'Bell'))
    g=verify(plan,state)
    assert g['revision']==4 and g['edited_slots']==g['replayed_roots']==0 and g['reused_pairs']>0
    files=list(state.glob('index-*.sqlite'))
    assert len(files)==1
    with files[0].open('ab') as fp:
        fp.write(b'torn write')
    assert 'checksum mismatch' in rejected()


def test_edits(folder):
    folder.mkdir()
    plan=graph(folder)
    state=folder/'state'
    rows=[[k,p,q,v,''] for k,p,q,v in [
        ('a','c','','1'),('b','a','a','1'),('c','b','b','1'),('d','a','','1'),
        ('e','x','c','1'),('x','y','','1'),('y','z','','1'),('z','x','','1')]]
    revised=[r[:] for r in rows]
    revised[0][3]='2'
    revised[-1][3]='3'
    write(folder,rows,revised)
    verify(plan,state)
    # Incoming paths from the new predecessor must be invalidated too.
    revised[3][1]='y'
    write(folder,rows,revised)
    record=verify(plan,state)
    assert record['dirty_keys']==1 and 0<record['replayed_roots']
    revised[3][1]='missing'
    for key in ['missing','missing','α','', 'a,b','"中\r\n文"']:
        revised.append([key,'a','a','1',''])
        write(folder,rows,revised)
        verify(plan,state)
    for _ in range(6):
        revised.pop()
        write(folder,rows,revised)
        verify(plan,state)
    # Baseline edits, field revisions, moves, conflicts and cycle rewiring.
    rng=random.Random(1961)
    keys=['a','b','c','d','e','x','y','z','','000','💡','x,\na']
    for _ in range(int(os.environ.get('MF_LINEAGE_REVISIONS','22'))):
        seq=rng.choice([rows,revised])
        if rng.random()<0.18:
            seq.insert(rng.randrange(len(seq)+1),[rng.choice(keys) for j in range(4)]+['note'])
        elif len(seq)>2 and rng.random()<0.2:
            seq.pop(rng.randrange(len(seq)))
        elif seq:
            rng.choice(seq)[rng.randrange(5)]=rng.choice(keys)
        write(folder,rows,revised)
        verify(plan,state)
    write(folder,[],[])
    verify(plan,state)
    write(folder,revised,rows)
    verify(plan,state)


def test_many(folder):
    folder.mkdir()
    # More than 16 distinct names exercises the partial last MFD1 parent.
    p=graph(folder)
    obj=json.loads(p.read_bytes())
    for i in range(11):
        obj['tables'].append(dict(name='t'+str(i),keys=['k'],before='./前'+str(i),after='新'+str(i)))
        for k in ('before','after'):
            (folder/obj['tables'][-1][k]).write_bytes(b'k,a\n1,B\n')
    p.write_text(json.dumps(obj),encoding='utf-8')
    write(folder,[['row','row','row','10','']])
    v=verify(p,folder/'state')
    assert v['files']==24
    (folder/'新3').write_bytes(b'k,a\n2,B\n')
    v=verify(p,folder/'state')
    assert v['dirty_keys']==2 and v['parsed_rows']==1


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        test_restore(base/'restore')
        test_edits(base/'edits')
        test_many(base/'many')
    print('Lineage revisions agree with fresh joins, recursive SQL, CSV row spans and independent SHA-256.')
