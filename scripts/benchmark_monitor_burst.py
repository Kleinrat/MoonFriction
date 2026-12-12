"""High-cardinality monitor stress: every individual group vanishes, twice."""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import tempfile
from benchmark_delivery_scale import measured, sha

ROOT = Path(__file__).resolve().parents[1]


def verify(work, size, timeout):
    if not 100 <= size <= 10000000:
        raise ValueError('Choose 100..10000000 groups')
    header = 'account,region\n'
    full = work / 'full.csv'
    empty = work / 'empty.csv'
    with full.open('w', encoding='utf8', newline='') as out:
        out.write(header)
        for i in range(size):
            out.write(f'{i:08d},r{i:08d}\n')
    empty.write_bytes(header.encode())
    files = [full, full, empty, full, empty]
    frames = [dict(date=f'2026-12-{i+1:02d}', revision=0, files={'accounts': f.name})
              for i, f in enumerate(files)]
    plan = dict(tables=[dict(name='accounts', keys=['account'])], relationships=[],
                groups=['region'], cycle='all', identity='stable', window=2,
                min_history=2, min_drop=1, mad_multiplier=3, snapshots=frames)
    (work / 'plan.json').write_text(json.dumps(plan), encoding='utf8')
    scratch = work / 'scratch'
    scratch.mkdir()
    response, stats = measured(work, ROOT / 'scripts/cli.mjs', ['monitor', 'plan.json'],
                               1, scratch, timeout)
    assert response['mode'] == 'external' and response['flagged_deliveries'] == 2
    timeline = response['timeline']
    assert [r['status'] for r in timeline] == ['warming_up', 'warming_up', 'alert', 'recovered', 'recurring']
    # One missing key and one volume alarm per group, plus the total alarm.
    total = 2 * size + 1
    first, repair, again = timeline[2:]
    assert [first['counts']['opened'], repair['counts']['resolved'], again['counts']['recurring']] == [total] * 3
    assert response['open_periods'] == [{'period': 'all', 'active': total}]
    assert not repair['active_count'] and repair['examples_truncated']
    assert not again['counts']['opened'] and not again['counts']['resolved']
    assert len(again['recurring']) == 50 and all(r['previous'] == frames[2]['date']+'#0' for r in again['recurring'])
    for row in [first, again]:
        assert row['active_count'] == total and row['examples_truncated']
        assert row['counts']['missing'] == row['counts']['volume_drops'] == size
        assert row['counts']['missing_sequences'] == 0
        assert len(row['missing']) == len(row['volume']['drops']) == 50
        assert row['volume']['total']['median'] == size and row['volume']['total']['observed'] == 0
        for gap in row['missing']:
            key, = gap['key']
            assert gap['group'] == ['r'+key] and gap['reason'] == 'group_disappeared'
            assert gap['old_lines'] == [int(key)+2]*2
    return dict(os=platform.system(), machine=platform.machine(),
                node=subprocess.check_output(['node', '-v'], text=True).strip(),
                full_sha256=sha(full), empty_sha256=sha(empty), groups=size, deliveries=len(timeline),
                resolved=repair['counts']['resolved'], recurring=again['counts']['recurring'],
                full_counts_verified=True, measurements=stats, memory_mib=16, node_old_space_mib=256)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O to verify all assertions.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=10000)
    parser.add_argument('--timeout', type=int, default=1800)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(verify(Path(temp).resolve(), args.rows, args.timeout), indent=2))
