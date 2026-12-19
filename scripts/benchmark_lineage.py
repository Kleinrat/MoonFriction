"""Run the external field graph on complete snapshots with an independent SQL oracle."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import tempfile
from benchmark_delivery_scale import measured, sha

ROOT = Path(__file__).resolve().parents[1]


def generate(folder, n, burst=False):
    if not 128 <= n <= 100_000_000:
        raise ValueError('Choose 128 to 100000000 orders')
    for name, price in [('prior', '10'), ('today', '15')]:
        (folder / (name + '.csv')).write_text(
            'city,sku,price\nnorth,001,' + price + '\nsouth,001,10\n', encoding='utf-8')
    with (folder / 'orders.csv').open('w', encoding='utf-8', newline='') as f:
        f.write('id,region,product,quote,notes\n')
        for i in range(n):
            memo = '"line one,中文\r\nline ""two"""' if i % 10007 == 0 else 'settled'
            region = 'north' if burst or i % (n // 8) == 0 else 'south'
            f.write(f'{i:09d},{region},001,10,{memo}\n')
    (folder / 'invoices.csv').write_text('inv,ord,total\nA,000000000,30\nB,000000001,40\n', encoding='utf-8')
    plan = {'tables': [
        dict(name='catalog', before='prior.csv', after='today.csv', keys=['city', 'sku']),
        dict(name='orders', before='orders.csv', after='orders.csv', keys=['id']),
        dict(name='invoices', before='invoices.csv', after='invoices.csv', keys=['inv'])],
        'relationships': [dict(parent='catalog', child='orders', references=['region', 'product']),
                          dict(parent='orders', child='invoices', references=['ord'])],
        'mappings': [dict(relationship_index=0, source='price', target='quote', mode='copy'),
                     dict(relationship_index=1, source='quote', target='total', mode='dependency')]}
    (folder/'plan.json').write_text(json.dumps(plan), encoding='utf-8')


def load(db, folder, name, columns):
    with (folder / (name + '.csv')).open('r', encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, strict=True)
        header = next(reader)
        selected = [header.index(c) for c in columns.split(',')]
        width = len(selected) + 2
        db.execute('CREATE TABLE ' + name + '(' + columns + ',lo,hi)')
        def rows():
            start = reader.line_num + 1
            for record in reader:
                assert len(record) == len(header)
                yield [record[i] for i in selected] + [start, reader.line_num]
                start = reader.line_num + 1
        db.executemany('INSERT INTO ' + name + ' VALUES(' + ','.join('?'*width) + ')', rows())


def compare(folder, result):
    db = sqlite3.connect(str(folder/'independent.db'))
    try:
        db.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-4096;')
        for name, cols in [('orders','id,region,product,quote'), ('prior','city,sku,price'),
                           ('today','city,sku,price'), ('invoices','inv,ord,total')]:
            load(db, folder, name, cols)
        db.executescript('''CREATE TEMP TABLE stale AS SELECT o.id,o.lo,o.hi,b.price,a.price new_price
            FROM orders o JOIN prior b ON o.region=b.city AND o.product=b.sku
            JOIN today a ON a.city=b.city AND a.sku=b.sku WHERE o.quote=b.price AND o.quote<>a.price;
            CREATE TEMP TABLE bills AS SELECT i.inv,i.lo,i.hi,s.id FROM invoices i JOIN stale s ON i.ord=s.id;''')
        stale = {k: (lo,hi) for k,lo,hi in db.execute('SELECT id,lo,hi FROM stale')}
        bills = {k: (lo,hi,p) for k,lo,hi,p in db.execute('SELECT * FROM bills')}
        orders = db.execute('SELECT count(*) FROM orders').fetchone()[0]
    finally:
        db.close()
    assert not result['examples_truncated']
    assert result['mappings'][0]['stable_links'] == result['mappings'][0]['current_links'] == orders
    assert result['roots_count'] == len(stale)+1
    assert result['mappings'][0]['mismatch_counts'] == {'introduced':len(stale)}
    assert result['direct_count'] == len(stale) and result['potential_count'] == 2*len(bills)
    cells = result['cells']
    def loc(i):
        r = cells[i]['record']
        assert r['old_lines'] == r['new_lines']
        return r['table'],r['key'][0],*r['new_lines']
    observed, downstream = {}, set()
    for r in result['roots']:
        for effect in r['affected']:
            tab,k,lo,hi = loc(effect['target'])
            if effect['kind'] == 'direct_mismatch':
                assert tab == 'orders' and loc(r['cell'])[0] == 'catalog'
                observed[k] = (lo,hi)
            else:
                assert tab == 'invoices'
                downstream.add((effect['hops'], k, lo, hi, loc(effect['path'][-2]['cell'])[1]))
    assert observed == stale
    assert downstream == {(distance, key, *value) for distance in [1,2] for key,value in bills.items()}
    return dict(order_rows=orders, stale=len(stale), invoices=len(bills), verified_paths=len(stale)+len(downstream))


def compare_burst(folder, result):
    # Do not construct a Python set proportional to the incident count.
    db = sqlite3.connect(str(folder/'burst.db'))
    try:
        for name, cols in [('orders','id,region,product,quote'), ('prior','city,sku,price'),
                           ('today','city,sku,price'), ('invoices','inv,ord,total')]:
            load(db, folder, name, cols)
        db.executescript("""CREATE TEMP TABLE stale AS SELECT o.id,o.lo,o.hi
            FROM orders o JOIN prior b ON o.region=b.city AND o.product=b.sku
            JOIN today a ON a.city=b.city AND a.sku=b.sku WHERE o.quote=b.price AND o.quote<>a.price;""")
        n = db.execute('SELECT count(*) FROM orders').fetchone()[0]
        stale = db.execute('SELECT count(*) FROM stale').fetchone()[0]
        downstream = db.execute('SELECT count(*) FROM invoices i JOIN stale s ON s.id=i.ord').fetchone()[0]
        assert result['examples_truncated'] and result['mappings'][0]['mismatch_counts']=={'introduced':stale}
        assert result['roots_count']==1+stale and result['direct_count']==stale
        assert result['potential_count']==2*downstream and result['affected_count']==stale+2*downstream
        assert result['tables'][1]['direct_affected_rows']==stale
        assert result['tables'][2]['potential_affected_rows']==downstream
        sample=result['mappings'][0]['mismatches']
        assert len(sample)==50
        for event in sample:
            record=result['cells'][event['target']]['record']
            assert list(db.execute('SELECT lo,hi FROM stale WHERE id=?', record['key']).fetchone())==record['new_lines']
        return dict(order_rows=n, stale=stale, invoices=downstream, verified_samples=len(sample),
                    verified_counts=True,mode='burst')
    finally:
        db.close()


def bench(n, burst=False):
    with tempfile.TemporaryDirectory(prefix='mf-graph-') as tmp:
        work = Path(tmp)
        generate(work,n,burst)
        scratch = work/'scratch'
        scratch.mkdir()
        outcome,cost = measured(work, ROOT/'scripts/cli.mjs', ['lineage','plan.json'],1,scratch,3600)
        actual = (compare_burst if burst else compare)(work,outcome['report'])
        return dict(**actual,**cost, max_old_space_mib=256, memory_mib=16,
                    files={p.name:sha(p) for p in sorted(work.glob('*.csv'))},
                    machine=platform.system()+' '+platform.machine(),
                    node=subprocess.check_output(['node','--version'],text=True).strip(),
                    report_sha256=hashlib.sha256(json.dumps(outcome,sort_keys=True).encode()).hexdigest())


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--sizes',nargs='+',type=int,default=[20000])
    ap.add_argument('--burst',action='store_true')
    args = ap.parse_args()
    for size in args.sizes:
        print(json.dumps(bench(size,args.burst)),flush=True)
