"""Compare sparse/dense SQLite projections with a direct read of accepted windows."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
import tempfile

import indexed_monitor as idx
from test_indexed_monitor import reject
from test_native_monitor import deliveries


def expected(db, page):
    if not page["head"]:
        return []
    state = json.loads(json.loads(page["head"])[0])
    groups = {"[]"}
    for sample in [state["sample"], *(s for _, s in state["history"])]:
        groups.update(idx.encode(p["group"]) for p in sample["partitions"])
    return [["volume_drop", json.loads(key), json.loads(value)]
            for key, value in db.execute("SELECT k,v FROM items WHERE kind='volume_drop' ORDER BY k")
            if key in groups]


def check_page(db, batch):
    page = idx.project(db, batch)[0]
    assert [s for s in page["seen"] if s[0] == "volume_drop"] == expected(db, page)


def compare():
    batches = idx.decode(idx.encode(list(deliveries())))
    with closing(idx.connect(":memory:")) as db:
        for b in batches:
            check_page(db, b)
            idx.apply(db, [b])
        idx.audit(db)
    return len(batches)


def transaction(period, rev=0, group=None):
    puts = [] if group is None else [dict(key=["001"], group=[group, "北🌊"], values=[])]
    return dict(period=period, revision=rev, puts=puts, deletes=[], links=[], unlinks=[])


def relapse(path):
    with closing(idx.connect(path)) as db:
        tx = transaction
        stages = idx.apply(db, [tx(1, group="x"), tx(2), tx(3, group="y"), tx(3, 1, "x")])
        assert [r["status"] for r in stages["reports"]] == ["warming_up","warming_up","alert","recovered"]
    with closing(idx.connect(path, create=False)) as db:
        snapshot = idx.audit(db)
        repeat = tx(4, group="y")
        # Add unrelated historical keys inside a rolled-back transaction only.
        for size in (1, 1024, 1025):
            db.execute("BEGIN")
            try:
                for i in range(size-1):
                    key = idx.encode(["old", str(i)])
                    data = idx.encode(dict(period=1, revision=0))
                    db.execute("INSERT INTO items VALUES(?,?,?,?)",
                               ("volume_drop", key, data, idx.digest("volume_drop",key,data)))
                # These fake inserts deliberately bypass the inventory. Test
                # only the key selector, then require the public read to fail.
                body = idx.head(db)[1]
                keys = idx.volume_keys(db, body)
                selected = [["volume_drop", json.loads(k), json.loads(v)]
                            for k, v in db.execute("SELECT k,v FROM items WHERE kind='volume_drop' ORDER BY k")
                            if k in keys]
                assert selected == expected(db, {"head": body}) and len(selected) == 1
                if size > 1:
                    reject(ValueError, "inventory mismatch", lambda: idx.project(db, repeat))
                else:
                    check_page(db, repeat)
            finally:
                db.rollback()
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as bad:
            db.backup(bad)
            bad.execute("UPDATE items SET v='{}' WHERE kind='volume_drop'")
            reject(ValueError, "Damaged index record", lambda: idx.apply(bad,[repeat]))
            assert idx.head(bad)[0] == snapshot["sequence"]
        record, = idx.apply(db,[repeat])["reports"]
        assert record["status"] == "recurring"
        issue, = record["evidence"]
        assert issue["kind"] == "volume_drop" and issue["group"] == ["x","北🌊"]
        assert issue["previous"] == {"period":3, "revision":0}
        idx.audit(db)
        for statement, message in [
            ("UPDATE cursor SET head=CAST(head AS BLOB)", "Damaged index header"),
            ("UPDATE items SET v=CAST(v AS BLOB) WHERE kind='row'", "Damaged index record"),
        ]:
            broken = path.with_name("broken.db")
            with closing(sqlite3.connect(broken, isolation_level=None)) as bad:
                db.backup(bad)
                bad.execute(statement)
            p = subprocess.run([sys.executable, idx.__file__, broken, "--audit"], capture_output=True, text=True)
            assert p.returncode == 2 and message in p.stderr and not p.stdout and "Traceback" not in p.stderr



def impact_queries(size):
    # Mix two reverse ranges with a reassignment, an unlink and a child
    # outside both ranges. Exercise both empty and populated occurrence history.
    def tx(period, revision=0, **kwargs):
        return {**transaction(period, revision), **kwargs}

    parents = [dict(key=[key], group=["北"], values=[]) for key in ("a", "b", "c")]
    a, b, c = (r["key"] for r in parents)
    links = [[[str(i)], [a, b][i % 2]] for i in range(size)]
    links.extend([[["other"], c], [["untouched"], c]])
    with closing(idx.connect(":memory:")) as db:
        idx.apply(db, [tx(1, puts=parents, links=links), tx(2), tx(3)])
        remove = tx(4, deletes=[b, a])
        fix = tx(4, 1, puts=parents[:2])
        idx.apply(db, [remove, fix])
        change = tx(5, deletes=[a, b], links=[[["0"], c], [["other"], a]], unlinks=[["1"]])
        statements = []
        db.set_trace_callback(lambda sql: statements.append(sql.lstrip()[:6]))
        page = idx.project(db, change)[0]
        db.set_trace_callback(None)
        # A full relational read is independent of the host's selective query.
        included = {idx.encode(k) for k, _ in links if k != ["untouched"]}
        expected_links = [[json.loads(k), json.loads(v)] for k,v in db.execute(
            "SELECT k,v FROM items WHERE kind='link' ORDER BY k") if k in included]
        assert page["links"] == expected_links and len(expected_links) == size + 1
        actual = [s for s in page["seen"] if s[0] == "broken_reference"]
        prior = [[kind,json.loads(k),json.loads(v)] for kind,k,v in db.execute(
            "SELECT kind,k,v FROM items WHERE kind='broken_reference' ORDER BY k") if k in included]
        assert actual == prior and len(prior) == size
        original = idx.encode(page)
        patch = idx.evaluate(page, change)
        assert idx.encode(page) == original
        assert idx.apply(db, [change])["reports"] == [patch["report"]]
        return statements.count("SELECT")


if __name__ == "__main__":
    assert impact_queries(4) == impact_queries(1024)
    with tempfile.TemporaryDirectory() as root:
        relapse(Path(root)/"state.db")
    print("Verified recovery, occurrence thresholds, damaged data and", compare(), "delivery projections.")
