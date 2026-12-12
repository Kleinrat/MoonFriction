"""Exercise restart, missing-record, upgrade and stale-checkpoint behavior."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

import indexed_monitor as monitor

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples/indexed-monitor'
START, REPAIR = (json.loads((EXAMPLE / name).read_bytes()) for name in ('start.json', 'repair.json'))


def invoke(database, *args, expected=0, env=None):
    p = subprocess.run([sys.executable, '-B', monitor.__file__, database, *args],
                       env=env, capture_output=True, timeout=60)
    assert p.returncode == expected and b'Traceback' not in p.stderr, (p.returncode, p.stderr[:300])
    if expected:
        assert not p.stdout and p.stderr
        return p.stderr.decode()
    return json.loads(p.stdout.decode('utf-8'))


def state(db):
    return list(db.iterdump())


def clone(db, path):
    with closing(sqlite3.connect(path)) as dest:
        db.backup(dest)


def old_copy(db, path):
    # Build the three original tables without triggers. A separate replay
    # against an actual earlier CLI checks that this reconstruction is faithful.
    with closing(sqlite3.connect(path)) as old:
        for kind in ('table', 'index'):
            for name, sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type=? AND sql IS NOT NULL", (kind,)):
                if name == 'write_guard':
                    continue
                old.execute(sql)
                if kind == 'table':
                    rows = list(db.execute(f'SELECT * FROM {name}'))
                    if rows:
                        old.executemany(f'INSERT INTO {name} VALUES({",".join(["?"] * len(rows[0]))})', rows)
        old.execute("PRAGMA user_version=1")
        old.commit()


def damage_cases(src, folder):
    statements = [
        "DELETE FROM items WHERE kind='link'",
        "DELETE FROM items WHERE kind='volume_drop'",
        "DELETE FROM items WHERE kind='broken_reference'",
        "DELETE FROM items WHERE kind='missing_key'",
        "DELETE FROM items WHERE kind='before'",
        "DELETE FROM items WHERE kind='row'",
        "UPDATE items SET v=CAST(v AS BLOB) WHERE kind='row'",
        "INSERT INTO items VALUES('row','[]','{}','bad')",
        "UPDATE receipts SET input=CAST(input AS BLOB) WHERE seq=1",
        "UPDATE receipts SET state=CAST(state AS BLOB) WHERE seq=4",
        "DELETE FROM receipts WHERE seq=1",
        "DELETE FROM receipts WHERE seq=3",
        "DELETE FROM receipts WHERE seq=4",
        "DELETE FROM write_guard",
        "DROP TRIGGER mf_items_DELETE",
        "UPDATE cursor SET head='malformed'",
    ]
    incoming = folder / 'repeat.json'
    incoming.write_text(json.dumps(REPAIR[1]))
    for i, stmt in enumerate(statements):
        path = folder / f'damaged-{i}.db'
        clone(src, path)
        with closing(sqlite3.connect(path, isolation_level=None)) as other:
            changed = other.execute(stmt).rowcount
            assert changed != 0, stmt
            before = state(other)
        for args in [('--apply', incoming, '--keep', '1'), ('--audit',), ('--upgrade-guard',)]:
            invoke(path, *args, expected=2)
        with closing(sqlite3.connect(path)) as db:
            assert before == state(db), stmt
    return len(statements)


def migration(src, folder, next_report):
    path = folder / 'legacy.db'
    old_copy(src, path)
    broken = folder / 'bad-legacy.db'
    old_copy(src, broken)
    with closing(sqlite3.connect(broken, isolation_level=None)) as db:
        db.execute("DELETE FROM items WHERE kind='link'")
        before = state(db)
        for args in [('--upgrade-guard',), ('--apply', folder/'repeat.json')]:
            assert 'inventory' in invoke(broken, *args, expected=2)
        assert before == state(db) and db.execute("PRAGMA user_version").fetchone() == (1,)
    with closing(monitor.connect(path, create=False)) as db:
        assert monitor.schema(db) == 1
        assert monitor.apply(db, [REPAIR[1]]) == next_report
        snapshot = monitor.audit(db)
        assert monitor.schema(db) == 1
    for changed in [True, False]:
        result = invoke(path, '--upgrade-guard')
        assert result == dict(snapshot, storage_version=2, upgraded=changed)
    with closing(monitor.connect(path, create=False)) as db:
        assert monitor.audit(db) == snapshot
        assert monitor.apply(db, [REPAIR[2]], expected_receipt=snapshot['receipt'])['sequence'] == 6


def receipts(folder):
    # Same sequence and final contents, different history. A sequence check
    # alone cannot distinguish them after the retention horizon.
    alt = json.loads(json.dumps(START))
    alt[0]['puts'][0]['values'] = ['previous tea']
    alt[1]['puts'] = [START[0]['puts'][0]]
    original = None
    for i, batches in enumerate((START, alt)):
        path = folder / f'branch-{i}.db'
        with closing(monitor.connect(path)) as db:
            result = monitor.apply(db, batches, keep=1)
            if original is None:
                original = result
                continue
            assert result['sequence'] == original['sequence'] and result['receipt'] != original['receipt']
            before = state(db)
            args = ['--apply', EXAMPLE/'repair.json', '--expected', '3', '--expected-receipt']
            assert 'Unexpected receipt' in invoke(path, *args, original['receipt'], expected=2)
            assert before == state(db)
            ok = invoke(path, *args, result['receipt'], '--verify-before')
            assert ok['sequence'] == 6 and monitor.audit(db)['receipt'] == ok['receipt']


def inputs(folder):
    path, data = folder / '中文.db', folder / '北区.json'
    data.write_bytes(json.dumps(START, ensure_ascii=False).replace('north', '北区🌊').encode())
    run = invoke(path, '--apply', data, env=dict(os.environ, PYTHONIOENCODING='ascii'))
    assert '北区🌊' in json.dumps(run, ensure_ascii=False)
    assert invoke(path, '--audit')['receipt'] == run['receipt']
    invoke(path, '--apply', data, '--keep', str(2**67), expected=2)
    data.write_bytes(b'['*2000 + b'0' + b']'*2000)
    invoke(path, '--apply', data, expected=2)
    with closing(monitor.connect(path, create=False)) as db:
        for kwargs in (dict(keep=True), dict(keep=1.5), dict(keep=float('nan')), dict(expected=False),
                       dict(expected=3.0), dict(expected_receipt='short')):
            try:
                monitor.apply(db, REPAIR, **kwargs)
            except ValueError:
                pass
            else:
                raise AssertionError(kwargs)
        assert monitor.audit(db)['receipt'] == run['receipt']


def run(folder):
    with closing(monitor.connect(':memory:')) as src:
        monitor.apply(src, START + REPAIR[:1])
        cases = damage_cases(src, folder)
        with closing(monitor.connect(':memory:')) as healthy:
            src.backup(healthy)
            reads = []
            healthy.set_trace_callback(reads.append)
            result = monitor.apply(healthy, [REPAIR[1]])
            healthy.set_trace_callback(None)
            assert not any('integrity_check' in q.lower() for q in reads)
            events = result['reports'][0]['evidence']
            assert len(events) == 4 and all(e['transition'] == 'recurring' for e in events)
            # A full verify and the write must be in the same lock interval.
            healthy.set_trace_callback(reads.append)
            monitor.apply(healthy, [REPAIR[2]], verify=True)
            begin = max(i for i, stmt in enumerate(reads) if stmt == 'BEGIN IMMEDIATE')
            assert any('integrity_check' in q.lower() for q in reads[begin:])
            assert [q for q in reads[begin:] if q in ('ROLLBACK','COMMIT')] == ['COMMIT']
        migration(src, folder, result)
    receipts(folder)
    inputs(folder)
    print(json.dumps(dict(damage_rejected=cases, verified_resumption=True, migration=True,
                          fork_rejected=True, utf8=True, atomic_audit=True), sort_keys=True))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Python assertions must be enabled')
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
