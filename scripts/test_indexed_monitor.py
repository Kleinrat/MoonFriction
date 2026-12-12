"""Replay through fresh SQLite connections and processes; no engine as oracle."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import indexed_monitor as idx
from test_native_monitor import deliveries, oracle, digest, batch


def reject(exc, message, fn):
    try:
        fn()
    except exc as error:
        assert message in str(error), str(error)
    else:
        raise AssertionError(message)


def test(path):
    batches = idx.decode(idx.encode(list(deliveries())))
    with closing(sqlite3.connect(":memory:")) as db:
        reference = oracle(db, batches)
    reports = []
    for i,b in enumerate(batches):
        with closing(idx.connect(path,create=(i==0))) as db:
            r = idx.apply(db,[b],expected=i,keep=6)
            assert r["reports"] == [reference[i]], i
            reports += r["reports"]
            if i == 1:
                assert r["reads"][0]["links"] == 0
    with closing(idx.connect(path,create=False)) as db:
        before = idx.audit(db)
        assert before["retained"]==6
        more = idx.decode(idx.encode([batch(49),batch(50)]))
        reject(ValueError, "Stale writer", lambda:idx.apply(db,more,expected=0))
        reject(ValueError, "Period out of order", lambda:idx.apply(db,[more[0],batches[0]]))
        bad = dict(more[1],puts=[{"key":["x"],"group":["a"],"values":[2]}])
        reject(ValueError, "Expected array of strings",lambda:idx.apply(db,[more[0],bad]))
        reject(ValueError,"Duplicate JSON key",lambda:idx.decode('{"period":1,"period":2}'))
        db.execute("""CREATE TEMP TRIGGER fail_commit BEFORE INSERT ON receipts
                    WHEN new.seq=73 BEGIN SELECT raise(ABORT,'interrupted'); END""")
        reject(sqlite3.IntegrityError,"interrupted",lambda:idx.apply(db,more))
        assert before == idx.audit(db)
        # Crash the host after data writes but before commit, using a second process.
        code = """import indexed_monitor as idx,sys,os
db=idx.connect(sys.argv[1],create=False)
db.execute('BEGIN IMMEDIATE')
db.execute("DELETE FROM items WHERE kind='row'")
os._exit(17)"""
        proc = subprocess.run([sys.executable,"-c",code,str(path)],cwd=idx.ROOT/"scripts")
        assert proc.returncode==17 and idx.audit(db)==before
        for statement, message in [
            ("DELETE FROM items WHERE kind='link'", "inventory mismatch"),
            ("UPDATE items SET v='[]' WHERE kind='row'", "Damaged index record"),
            ("DELETE FROM receipts WHERE seq=69", "Damaged receipt chain"),
            ("DELETE FROM receipts WHERE seq=71", "Receipt does not match"),
            ("UPDATE cursor SET head='{}'", "Damaged index header")
        ]:
            with closing(sqlite3.connect(":memory:",isolation_level=None)) as corrupt:
                db.backup(corrupt)
                corrupt.execute(statement)
                reject(ValueError,message,lambda:idx.audit(corrupt))
    status = subprocess.check_output([sys.executable,str(idx.ROOT/"scripts/indexed_monitor.py"),path,"--compact"])
    assert json.loads(status)==before
    with closing(idx.connect(path,create=False)) as db:
        after=idx.apply(db,more,expected=71,keep=6)
        assert after["sequence"]==73
        assert idx.audit(db)["retained"]==6
        with closing(sqlite3.connect(":memory:")) as truth:
            assert after["reports"]==oracle(truth,batches+more)[-2:]
    # Exercise transition logic on JS and Wasm with the exact same page.
    for target in ("js","wasm-gc"):
        with closing(idx.connect(":memory:")) as db:
            for i,b in enumerate(batches[:8]):
                page,_,_=idx.project(db,b)
                request=idx.encode(dict(page=page,batch=b))
                raw=subprocess.check_output(["moon","run","examples/indexed-monitor","--target",target,"--",request],cwd=idx.ROOT)
                patch=json.loads(raw)
                assert patch==idx.evaluate(page,b), (target,i)
                idx.apply(db,[b])
    return dict(batches=len(batches), reports_sha256=digest(reports), sqlite_oracle_sha256=digest(reference), retained=6, indexed=before["indexed"],
                native_js_wasm_gc_equal=8, restart_after_crash=True, damaged_copies_rejected=5,
                stale_writer_rejected=True, atomic_multi_batch=True, compact_reopened=True)


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(idx.encode(test(Path(tmp)/"delivery.db")))
