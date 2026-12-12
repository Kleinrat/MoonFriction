"""Measure restart + one deletion, including process startup and input reading."""
import argparse
from contextlib import closing
import json
import platform
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
import indexed_monitor as idx


def batch(period, revision=0, **changes):
    return dict(dict(puts=[], deletes=[], links=[], unlinks=[], period=period, revision=revision), **changes)


def row(i, marker="v"):
    return {"key":[str(i)], "group":[str(i % 4)], "values":[marker]}


def build(path, n, days, history):
    started = time.perf_counter()
    with closing(idx.connect(path)) as db, history.open("wb") as raw:
        raw.write(b"[")
        def commit(b):
            idx.apply(db, [b])
            raw.write(idx.encode(b).encode() + b",")
        for j, start in enumerate(range(0,n,5000)):
            ids = range(start,min(n,start+5000))
            commit(batch(1,j,puts=[row(i) for i in ids],links=[[["order",str(i)],[str(i)]] for i in ids]))
        for period in range(2,days+1):
            commit(batch(period, puts=[row(0, str(period))]))
        final = batch(days+1,deletes=[[str(n-1)]])
        raw.write(idx.encode(final).encode()+b"]")
        before = idx.audit(db)
        assert before["indexed"]["row"] == before["indexed"]["link"] == n
    return final, before, time.perf_counter()-started


def run(root, n, days, repeat, replay):
    path = root/"state.db"
    history = root/"batches.json"
    delta, initial, build_seconds = build(path,n,days,history)
    samples = {"index":[],"replay":[]}
    expected = None
    start_size = path.stat().st_size
    for round_no in range(repeat):
        for mode in (["replay","index"] if round_no%2 else ["index","replay"]):
            if mode == "replay" and not replay:
                continue
            start = time.perf_counter_ns()
            if mode == "index":
                with closing(idx.connect(path,create=False)) as db:
                    db.execute("BEGIN")
                    page, _, _ = idx.project(db,delta)
                    result = idx.evaluate(page,delta)["report"]
                    db.rollback()
            else:
                with history.open("rb") as stream:
                    result = json.loads(subprocess.check_output([str(idx.EXE),"--stdin"],stdin=stream))
            samples[mode].append(round((time.perf_counter_ns()-start)/1e6,3))
            if expected is not None:
                assert result == expected
            expected = result
    with closing(idx.connect(path,create=False)) as db:
        applied = idx.apply(db,[delta],expected=initial["sequence"])
        assert applied["reports"] == [expected]
        assert applied["reads"][0]["rows"] == applied["reads"][0]["links"] == 1
        assert expected["sample"]["total"] == n-1 and expected["status"] == "alert"
        assert expected["checked_rows"] == expected["checked_links"] == 1
        assert [e["kind"] for e in expected["evidence"]] == [
            "broken_reference","missing_key","volume_drop","volume_drop"]
        assert expected["evidence"][0]["key"] == ["order",str(n-1)]
        assert expected["evidence"][1]["key"] == [str(n-1)]
    return dict(rows=n,links=n,periods=days,build_and_audit_seconds=round(build_seconds,3),
                sqlite_bytes=start_size,source_history_bytes=history.stat().st_size,
                retained_receipts=initial["retained"],measurements_ms=samples,
                median_ms={k:statistics.median(v) for k,v in samples.items() if v},
                reads=applied["reads"][0],report_sha256=idx.digest(expected),
                same_as_replay=True if replay else None)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rows",type=int,default=10000)
    p.add_argument("--periods",type=int,default=64)
    p.add_argument("--repeat",type=int,default=3)
    p.add_argument("--index-only",action="store_true",help="skip full replay on large inputs")
    args=p.parse_args()
    if args.rows < 4 or args.periods < 3 or args.repeat < 1:
        p.error("need at least 4 rows, 3 periods, 1 round")
    with tempfile.TemporaryDirectory() as tmp:
        report = run(Path(tmp), args.rows,args.periods,args.repeat,not args.index_only)
    print(idx.encode(dict(host=platform.system(),arch=platform.machine(),**report)))
