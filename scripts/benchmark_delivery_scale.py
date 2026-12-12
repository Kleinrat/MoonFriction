"""Reproduce large delivery, reference and propagation checks from generated files.

The oracle uses ordered Python tuple comparisons and small dimension lookups.
No SQLite, application projection code or generated list of expected keys.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def fixture(work, size):
    if size < 128 or size > 99999990:
        raise ValueError("Choose 128..99999990 rows")
    (work / 'depots.csv').write_text('id\nX\nA\nB\n', encoding='utf-8')
    (work / 'current.csv').write_text('id\nA\nB\n', encoding='utf-8')
    (work / 'shipments.csv').write_text(
        'shipment,tenant,order\nS0,t,00000000\nS1,t,00000097\nS2,t,00000007\n', encoding='utf-8')
    for side in ('old', 'new'):
        with (work / (side + '.csv')).open('w', encoding='utf-8', newline='') as f:
            f.write('tenant,order,region,memo\n')
            for i in range(size):
                if side == 'new' and i in (97, 98):
                    continue
                group = 'X' if i == 0 else ('A' if i < 100 else 'B')
                if side == 'new' and i == 7:
                    group = 'B'
                memo = ('"x,\ny"' if not i else
                        'corrected' if side == 'new' and i == size - 1 else f'm{i}')
                f.write(f't,{i:08d},{group},{memo}\n')
            if side == 'new':
                f.write(f't,{size:08d},A,m97\nt,{size + 1:08d},A,new\n')
    plan = {'tables': [
        dict(name='depots', before='depots.csv', after='current.csv', keys=['id']),
        dict(name='orders', before='old.csv', after='new.csv', keys=['tenant', 'order']),
        dict(name='shipments', before='shipments.csv', after='shipments.csv', keys=['shipment'])],
        'relationships': [dict(parent='depots', child='orders', references=['region']),
                          dict(parent='orders', child='shipments', references=['tenant', 'order'])]}
    (work / 'plan.json').write_text(json.dumps(plan), encoding='utf-8')


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for part in iter(lambda: f.read(1048576), b''):
            h.update(part)
    return h.hexdigest()


def ordered(file):
    with file.open(encoding='utf-8', newline='') as f:
        rows = csv.reader(f, strict=True)
        assert next(rows) == ['tenant', 'order', 'region', 'memo']
        prev = ()
        for tenant, order, region, memo in rows:
            key = tenant, order
            assert prev < key
            prev = key
            yield key, region, memo, rows.line_num


def oracle(work):
    def dimension(name):
        with (work / name).open(encoding='utf-8', newline='') as f:
            return list(csv.DictReader(f))
    depots = {r['id'] for r in dimension('depots.csv')} - {r['id'] for r in dimension('current.csv')}
    shipments = {(r['tenant'], r['order']): r['shipment'] for r in dimension('shipments.csv')}
    changes = dict(missing=[], added=[], moved=[], value_changed=[])
    effects = []
    left, right = ordered(work/'old.csv'), ordered(work/'new.csv')
    old, new = next(left, None), next(right, None)
    retained = 0
    while old or new:
        if new is None or (old and old[0] < new[0]):
            changes['missing'].append(old[0])
            if old[0] in shipments:
                effects.append(('orders', old[0], 'shipments', (shipments[old[0]],), 1))
            old = next(left, None)
        elif old is None or new[0] < old[0]:
            changes['added'].append(new[0])
            new = next(right, None)
        else:
            retained += 1
            if old[1] != new[1]:
                changes['moved'].append(old[0])
            if old[2] != new[2]:
                changes['value_changed'].append(old[0])
            if old[1] == new[1] and new[1] in depots:
                effects.append(('depots', (old[1],), 'orders', old[0], 1))
                if old[0] in shipments:
                    effects.append(('depots', (old[1],), 'shipments', (shipments[old[0]],), 2))
            old, new = next(left, None), next(right, None)
    return changes, effects, retained


def measured(work, cli, args, status, scratch, timeout):
    # wait4 measures only the fresh child, not the data generator or the oracle.
    if not hasattr(os, 'wait4') or not hasattr(os, 'fork'):
        raise RuntimeError("Run this benchmark on macOS or Linux")
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        command = ['node', '--max-old-space-size=256', str(cli), 'csv', *args,
                   '--external', '--memory-mib', '16', '--temp-dir', str(scratch)]
        started = time.perf_counter()
        pid = os.fork()
        if pid == 0:
            try:
                os.dup2(out.fileno(), 1)
                os.dup2(err.fileno(), 2)
                os.chdir(work)
                os.execvp(command[0], command)
            except BaseException:
                os._exit(127)
        peak = 0
        try:
            while True:
                done, code, usage = os.wait4(pid, os.WNOHANG)
                if done:
                    break
                if time.perf_counter() - started > timeout:
                    raise TimeoutError('Command timed out')
                size = 0
                for p in scratch.rglob('*'):
                    try:
                        if p.is_file():
                            size += p.stat().st_size
                    except FileNotFoundError:
                        pass
                peak = max(peak, size)
                time.sleep(0.1)
        except BaseException:
            os.kill(pid, signal.SIGKILL)
            os.wait4(pid, 0)
            raise
        elapsed = time.perf_counter()-started
        rss = usage.ru_maxrss / (1048576 if sys.platform == 'darwin' else 1024)
        out.seek(0)
        err.seek(0)
        code = os.waitstatus_to_exitcode(code)
        if code != status:
            raise RuntimeError((args[:2], code, err.read()[:1000], out.read()[:200]))
        data = json.load(out)
        assert data['complete'] and data['ok'] == (status == 0)
        assert not any(scratch.iterdir())
        return data, dict(wall_seconds=round(elapsed, 3), peak_rss_mib=round(rss, 2),
                          sampled_temp_bytes=peak, exit_code=code)


def check(work, cli, n, timeout):
    fixture(work, n)
    scratch = work / 'temp'
    scratch.mkdir()
    stats = {}

    def invoke(name, args, status):
        data, stats[name] = measured(work, cli, args, status, scratch, timeout)
        print(name, stats[name], file=sys.stderr, flush=True)
        return data

    trace = invoke('trace', ['trace', 'plan.json'], 1)['report']
    created = invoke('create', ['manifest', 'create', 'old.csv', 'delivery.ndjson',
                                '--batch-id', 'scale', '--key', 'tenant', '--key', 'order',
                                '--group', 'region'], 0)
    assert created['file_sha256'] == sha(work / 'old.csv')
    assert created['row_count'] == n
    pin = ['--manifest-sha256', created['manifest_sha256']]
    verified = invoke('verify_change', ['manifest', 'verify', 'delivery.ndjson', 'new.csv', *pin], 1)
    clean = invoke('verify_original', ['manifest', 'verify', 'delivery.ndjson', 'old.csv', *pin], 0)
    assert clean['file_match'] and clean['integrity_pin_checked']
    assert verified['integrity_pin_checked'] and not verified['file_match']
    details = verified['report']
    assert details['received_rows'] == details['expected_rows'] == n
    assert verified['received_file_sha256'] == sha(work / 'new.csv')
    changes, effects, retained = oracle(work)
    for category, keys in changes.items():
        assert details['counts'][category] == len(keys)
        assert sorted(tuple(d['key']) for d in details[category]) == sorted(keys)
        assert clean['report']['counts'][category] == 0
    assert details['missing_ranges'][0]['expected_lines'] == [100, 101]
    assert details['missing_sequences'][0]['count'] == 2
    assert details['counts']['rekey_suspicions'] == 1
    assert trace['tables'][1]['retained'] == retained
    assert trace['tables'][1]['old_rows'] == trace['tables'][1]['new_rows'] == n
    assert trace['relationships'][0]['findings'][0]['new_child_lines'] == [2, 3]
    assert trace['roots_count'] == len(changes['missing']) + 1
    assert trace['affected_count'] == len(effects)
    actual = [(r['root']['table'], tuple(r['root']['key']), e['target']['table'],
               tuple(e['target']['key']), e['hops']) for r in trace['roots'] for e in r['affected']]
    assert sorted(actual) == sorted(effects)
    return dict(rows_per_orders_snapshot=n, tables=len(trace['tables']), changes=changes,
                root_target_hops=effects, python_csv_verified=True, measurements=stats,
                file_bytes={f.name: f.stat().st_size for f in work.glob('*.csv')},
                manifest_bytes=(work / 'delivery.ndjson').stat().st_size,
                source_sha256=created['file_sha256'], received_sha256=verified['received_file_sha256'],
                pin=created['manifest_sha256'])


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O to verify all assertions.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes', nargs='+', type=int, default=[10000])
    parser.add_argument('--timeout', type=int, default=1800, help='seconds per command')
    parser.add_argument('--cli', type=Path, default=ROOT / 'scripts/cli.mjs')
    args = parser.parse_args()
    print(json.dumps(dict(os=platform.system(), machine=platform.machine(), python=platform.python_version(),
                          node=subprocess.check_output(['node', '-v'], text=True).strip(),
                          memory_mib=16, node_old_space_mib=256,
                          method='Fresh processes. wait4 peak RSS; visible scratch files sampled every 100 ms '
                                 'exclude unlinked SQLite files and final output. OS cache not flushed.')), flush=True)
    for size in args.sizes:
        with tempfile.TemporaryDirectory() as temp:
            print(json.dumps(check(Path(temp).resolve(), args.cli.resolve(), size, args.timeout)), flush=True)
