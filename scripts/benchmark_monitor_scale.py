"""Replay eight deliveries and independently check a streaming CSV oracle and history chain.

Run from source or the offline replay kit on macOS/Linux. For the full run use
--sizes 10000 1000000 10000000. Each completed size produces one JSON line.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
import csv
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

from benchmark_delivery_scale import measured, sha

ROOT = Path(__file__).resolve().parents[1]
ORDERS = ('full.csv', 'drop.csv', 'partial.csv', 'swap.csv')
STATUSES = ['warming_up', 'warming_up', 'normal', 'alert', 'partial_recovery',
            'recovered', 'recurring', 'recovered']


def fixture(work, n):
    if not 128 <= n <= 99999990:
        raise ValueError('Choose 128..99999990 orders')
    # Order numbers repeat across tenants. The two gaps are near the end of B.
    split = (n + 1) // 2
    gap = n - split - 3
    with ExitStack() as stack:
        files = [stack.enter_context((work / name).open('w', newline='', encoding='utf8'))
                 for name in ORDERS]
        for f in files:
            f.write('tenant,order,region,note\n')
        for i in range(n):
            if i < split:
                tenant, number, region = 'A', i, 'EW'[i % 2]
            else:
                tenant, number, region = 'B', i - split, 'N'
            note = '"check,\nagain"' if i in (0, n - 3) else 'ok'
            row = f'{tenant},{number:08d},{region},{note}\n'
            files[0].write(row)
            if i not in (n - 3, n - 2):
                files[1].write(row)
                files[3].write(row)
            if i != n - 2:
                files[2].write(row)
        for number in (n, n + 1):
            files[3].write(f'B,{number:08d},N,replacement\n')
    (work / 'shipments.csv').write_text(
        f'shipment,tenant,order\nS0,A,{gap:08d}\nS1,B,{gap:08d}\nS2,B,{gap+1:08d}\n', encoding='utf8')
    (work / 'parcels.csv').write_text('parcel,shipment\nP0,S0\nP1,S1\nP2,S2\n', encoding='utf8')
    frames = [(1, 0, 0), (2, 0, 0), (3, 0, 0), (4, 0, 1), (4, 1, 2), (4, 2, 0),
              (5, 0, 3), (5, 1, 0)]
    snapshots = [dict(date=f'2026-12-{day:02d}', revision=revision,
                      files=dict(orders=ORDERS[index], shipments='shipments.csv', parcels='parcels.csv'))
                 for day, revision, index in frames]
    plan = dict(tables=[dict(name='orders', keys=['tenant', 'order']),
                        dict(name='shipments', keys=['shipment']), dict(name='parcels', keys=['parcel'])],
                relationships=[dict(parent='orders', child='shipments', references=['tenant', 'order']),
                               dict(parent='shipments', child='parcels', references=['shipment'])],
                groups=['region'], cycle='all', identity='stable', window=2, min_history=2,
                min_drop=1, mad_multiplier=3, snapshots=snapshots)
    (work / 'plan.json').write_text(json.dumps(plan), encoding='utf8')
    return plan


def orders(path, counts):
    with path.open(encoding='utf8', newline='') as f:
        reader = csv.reader(f, strict=True)
        assert next(reader) == ['tenant', 'order', 'region', 'note']
        previous, end = (), reader.line_num
        for tenant, number, group, note in reader:
            key = (tenant, number)
            assert previous < key
            counts[group] += 1
            yield key, group, (end + 1, reader.line_num)
            previous, end = key, reader.line_num


def oracle(work, n):
    # Read each distinct snapshot once. All replacements sort after the baseline.
    counts = {name: Counter() for name in ORDERS}
    missing = {name: {} for name in ORDERS}
    readers = {name: orders(work / name, counts[name]) for name in ORDERS}
    baseline = readers.pop(ORDERS[0])
    heads = {name: next(stream) for name, stream in readers.items()}
    for key, group, lines in baseline:
        for name, stream in readers.items():
            head = heads[name]
            if head and head[0] == key:
                assert head[1] == group
                heads[name] = next(stream, None)
            else:
                assert not head or key < head[0]
                missing[name][key] = (group, lines)
                assert len(missing[name]) <= 2
    for name, stream in readers.items():
        assert int(heads[name] is not None) + sum(1 for _ in stream) == (2 if name == 'swap.csv' else 0)
    assert [sum(counts[f].values()) for f in ORDERS] == [n, n - 2, n - 1, n]
    assert len(counts['full.csv']) == 3 and counts['full.csv'] == counts['swap.csv']
    assert [len(missing[f]) for f in ORDERS] == [0, 2, 1, 2]
    assert missing['drop.csv'] == missing['swap.csv']
    assert set(missing['partial.csv']) < set(missing['drop.csv'])
    assert any(start != end for _, (start, end) in missing['drop.csv'].values())

    def small(file):
        with (work / file).open(encoding='utf8', newline='') as f:
            return list(csv.DictReader(f, strict=True))

    shipments = {r['shipment']: (r['tenant'], r['order']) for r in small('shipments.csv')}
    parcels = {r['parcel']: r['shipment'] for r in small('parcels.csv')}
    assert len(shipments) == len(parcels) == 3
    assert set(missing['drop.csv']) < set(shipments.values())
    assert set(parcels.values()) == set(shipments)
    return counts, missing, shipments, parcels


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def receipts(work, plan, hashes, result):
    policy = {k: v for k, v in plan.items() if k != 'snapshots'}
    previous = None
    history = work / 'history'
    assert len(list(history.iterdir())) == len(plan['snapshots'])
    for index, (frame, row) in enumerate(zip(plan['snapshots'], result['timeline']), 1):
        inputs = [hashes[frame['files'][t['name']]] for t in policy['tables']]
        assert row['input_sha256'] == inputs
        expected = dict(format='moonfriction.history.v1', policy_sha256=digest(canonical(policy)),
                        previous=previous, frame=frame, input_sha256=inputs)
        raw = (history / f'delivery-{index:04d}.json').read_bytes()
        assert raw == canonical(expected) + b'\n'
        previous = digest(raw)
    assert previous == result['history_sha256']


def volume(current, baseline, history_size):
    # Every accepted peer in this fixture is the same clean snapshot, so MAD is zero.
    answer = dict(ready=history_size == 2, history_size=history_size, drops=[])
    if answer['ready']:
        def score(group, observed, median):
            return dict(group=group, observed=observed, median=median, mad=0,
                        drop=median - observed, alert=observed < median)
        answer['total'] = score([], sum(current.values()), sum(baseline.values()))
        answer['drops'] = [score([g], current[g], value) for g, value in baseline.items()
                           if current[g] < value]
    return answer


def verify(plan, result, reference):
    counts, missing, shipments, parcels = reference
    timeline = result['timeline']
    assert result['complete'] and result['ok'] and not result['fail_on_history']
    assert result['deliveries'] == len(timeline) == len(plan['snapshots'])
    assert result['flagged_deliveries'] == 3 and result['open_periods'] == []
    assert [r['status'] for r in timeline] == STATUSES
    accepted, active, last_seen, evidence = [], set(), {}, []
    base = counts['full.csv']
    for frame, row in zip(plan['snapshots'], timeline):
        stamp = f"{frame['date']}#{frame['revision']}"
        name = frame['files']['orders']
        gaps = missing[name]
        assert row['delivery'] == stamp and row['period'] == 'all'
        assert row['ok'] == (not gaps) and row['baseline'] == accepted[-2:]
        assert row['rows'] == sum(counts[name].values())
        assert row['volume'] == volume(counts[name], base, min(len(accepted), 2))
        assert not row['unverified_missing_keys']
        reported = {tuple(m['key']): (m['group'][0], tuple(m['old_lines'])) for m in row['missing']}
        assert reported == gaps and len(row['missing']) == len(gaps)
        sequences = []
        if len(gaps) == 2:
            first, last = sorted(gaps)
            sequences.append(dict(group=[gaps[first][0]], first_key=list(first), last_key=list(last), count=2))
        assert row['missing_sequences'] == sequences
        main, child, downstream = row['tables']
        assert [t['table'] for t in row['tables']] == ['orders', 'shipments', 'parcels']
        assert not any(t['conflicts'] for t in row['tables'])
        assert main['old_rows'] == sum(base.values()) and main['new_rows'] == row['rows']
        assert main['removed'] == len(gaps) and main['retained'] == main['old_rows'] - len(gaps)
        assert main['added'] == row['rows'] - main['retained']
        broken = {s: key for s, key in shipments.items() if key in gaps}
        pending = [dict(watch=dict(relationship=0, key=[s]), reason='missing')
                   for s in broken if canonical(['reference', 0, [s]]) in active]
        assert row['unverified_references'] == pending
        affected = {p: broken[s] for p, s in parcels.items() if s in broken}
        assert child['direct_affected_rows'] == len(broken)
        assert downstream['potential_affected_rows'] == len(affected)
        direct, indirect = row['relationships']
        assert direct['current_matched_links'] == len(shipments) - len(broken)
        assert indirect['current_matched_links'] == len(parcels) and not indirect['findings']
        assert sorted((f['key'], f['new_reference'], f['new_status']) for f in direct['findings']) == sorted(
            ([s], list(key), 'missing') for s, key in broken.items())
        effects = [(key, 'shipments', s, 1) for s, key in broken.items()]
        effects.extend((key, 'parcels', p, 2) for p, key in affected.items())
        observed = [(tuple(r['root']['key']), e['target']['table'], e['target']['key'][0], e['hops'])
                    for r in row['affected'] for e in r['affected']]
        assert sorted(observed) == sorted(effects)
        issues = {canonical(['missing', key]) for key in gaps}
        issues.update(canonical(['reference', 0, [s]]) for s in broken)
        if row['volume'].get('total', {}).get('alert'):
            issues.add(canonical(['volume_total']))
        issues.update(canonical(['volume_group', d['group']]) for d in row['volume']['drops'])
        assert row['active_count'] == len(issues)
        assert sorted(map(canonical, row['resolved'])) == sorted(active - issues)
        assert sorted(map(canonical, row['opened'])) == sorted(issues - last_seen.keys())
        assert sorted((canonical(r['issue']), r['previous']) for r in row['recurring']) == sorted(
            (k, last_seen[k]) for k in issues - active if k in last_seen)
        active = issues
        last_seen.update(dict.fromkeys(issues, stamp))
        if not issues:
            accepted.append(stamp)
        else:
            evidence.append(dict(delivery=stamp, missing=[dict(key=k, old_lines=v[1]) for k, v in gaps.items()],
                                 root_target_hops=effects, recurring=row['recurring']))
    return evidence


def check(work, cli, n, timeout):
    started = time.perf_counter()
    plan = fixture(work, n)
    hashes = {f.name: sha(f) for f in sorted(work.glob('*.csv'))}
    assert len(set(hashes.values())) == 6
    generated = time.perf_counter() - started
    scratch = work / 'temp'
    scratch.mkdir()
    print(f'{n} orders: running monitor', file=sys.stderr, flush=True)
    result, stats = measured(work, cli, ['monitor', 'plan.json', '--history', 'history'], 0, scratch, timeout)
    print(f'{n} orders: {stats}, checking CSV and receipts', file=sys.stderr, flush=True)
    assert result['mode'] == 'external'
    started = time.perf_counter()
    assert all(sha(work / name) == value for name, value in hashes.items())
    reference = oracle(work, n)
    evidence = verify(plan, result, reference)
    receipts(work, plan, hashes, result)
    for row in result['timeline']:
        assert not row['examples_truncated']
        for field in ('missing', 'missing_sequences', 'affected', 'opened', 'resolved', 'recurring',
                      'unverified_missing_keys', 'unverified_references'):
            assert row['counts'][field] == len(row[field])
        assert row['counts']['volume_drops'] == len(row['volume']['drops'])
        assert row['counts']['affected_pairs'] == sum(len(r['affected']) for r in row['affected'])
    return dict(mode=result['mode'], complete=result['complete'], ok=result['ok'],
                rows_per_full_snapshot=n, distinct_orders_files=len(ORDERS), deliveries=result['deliveries'],
                rows_by_delivery=[r['rows'] for r in result['timeline']],
                statuses=[r['status'] for r in result['timeline']],
                flagged_deliveries=result['flagged_deliveries'], group_counts=reference[0],
                findings=evidence, input_sha256=hashes, file_bytes={f: (work / f).stat().st_size for f in hashes},
                history_sha256=result['history_sha256'], python_csv_verified=True, receipts_verified=True,
                generation_seconds=round(generated, 3), oracle_seconds=round(time.perf_counter()-started, 3),
                measurements=stats)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O to verify all assertions.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes', type=int, nargs='+', default=[10000])
    parser.add_argument('--timeout', type=int, default=1800, help='seconds per monitor process')
    parser.add_argument('--cli', type=Path, default=ROOT / 'scripts/cli.mjs')
    args = parser.parse_args()
    env = dict(os=platform.system(), machine=platform.machine(), python=platform.python_version(),
               node=subprocess.check_output(['node', '-v'], text=True).strip(),
               memory_mib=16, node_old_space_mib=256,
               method='Fresh process per size. wait4 peak RSS. Visible temporary files sampled every '
                      '100 ms, excluding unlinked files, inputs and receipts. OS cache not flushed.')
    for size in args.sizes:
        with tempfile.TemporaryDirectory() as temp:
            report = check(Path(temp).resolve(), args.cli.resolve(), size, args.timeout)
            print(json.dumps(dict(environment=env, **report)), flush=True)
