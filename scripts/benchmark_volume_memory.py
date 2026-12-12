"""Measure the native window, SQLite projection and Native stage separately."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import argparse
import json
import importlib.util
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def native(repo, example):
    return repo / "_build/native/release/build/examples" / example / (example + ".exe")


def batch(day, revision=0, puts=None):
    return dict(period=day, revision=revision, puts=puts or [], deletes=[], links=[], unlinks=[])


def row(key, group):
    return dict(key=[str(key)], group=["north", str(group)], values=[])


def setup(host, path, size, groups, incident):
    with closing(host.connect(path)) as db:
        initial = [row(i, i % groups) for i in range(size)]
        changes = [batch(1, puts=initial), batch(2)]
        if incident:
            changes.extend([batch(3, puts=[row(1, 0)]), batch(3, 1, [row(1, 1)])])
        else:
            changes.append(batch(3))
        changes.extend([batch(4), batch(5)])
        result = host.apply(db, changes)
        if incident:
            assert result["reports"][2]["status"] == "alert"
            assert result["reports"][3]["status"] == "recovered"
        check = host.audit(db)
        assert check["indexed"]["row"] == size
        assert check["indexed"]["volume_drop"] == int(incident)


def project(repo, database):
    sys.path.insert(0, str(repo / "scripts"))
    import indexed_monitor as host
    with closing(host.connect(database, create=False)) as db:
        db.execute("BEGIN")
        page, _, _ = host.project(db, batch(6))
        db.rollback()
    sys.stdout.write(host.encode(dict(page=page, batch=batch(6))))


def execute(cmd, stdin, out):
    with stdin.open("rb") as inp, out.open("wb") as dst:
        start = time.perf_counter_ns()
        child = subprocess.Popen(cmd, stdin=inp, stdout=dst)
        _, status, ru = os.wait4(child.pid, 0)
        duration = (time.perf_counter_ns() - start) / 1e6
        child.returncode = os.waitstatus_to_exitcode(status)
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, cmd)
    return dict(elapsed_ms=round(duration, 3),
                peak_rss_mib=round(ru.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024), 3))


def compare(tools, rounds, commands, inp, out):
    values = []
    digest = None
    for n in range(rounds):
        for name in list(tools)[::(-1 if n % 2 else 1)]:
            sample = execute(commands(tools[name]), inp, out)
            current = sha256(out.read_bytes()).hexdigest()
            if digest is None:
                digest = current
            assert current == digest, (name, digest, current)
            values.append(dict(tool=name, **sample))
    medians = {name: {key: round(statistics.median(
        s[key] for s in values if s["tool"] == name), 3)
        for key in ("elapsed_ms", "peak_rss_mib")} for name in tools}
    return dict(samples=values, medians=medians, sha256=digest)


def evaluate(args, base):
    import indexed_monitor as host
    tools = {"candidate": ROOT}
    if args.baseline:
        tools = {"baseline": args.baseline.resolve(), **tools}
    for root in tools.values():
        for name in ("volume-scale", "indexed-monitor"):
            if not native(root, name).is_file():
                raise SystemExit(f"Build Native release examples/{name} in {root}")
        for name in ("moon.pkg", "main.mbt"):
            source = Path("examples/volume-scale") / name
            assert (root/source).read_bytes() == (ROOT/source).read_bytes()
    output = dict(platform=platform.platform(), python=platform.python_version(),
                  sqlite=sqlite3.sqlite_version, rounds=args.rounds, window=[], index=[])
    output["sources"] = {k: {rel: sha256((r/rel).read_bytes()).hexdigest()
        for rel in ("examples/volume-scale/main.mbt", "src/core/csv_monitor.mbt",
                    "src/core/delivery_store.mbt", "src/core/delivery_index.mbt", "scripts/indexed_monitor.py",
                    "examples/indexed-monitor/main.mbt", "examples/indexed-monitor/moon.pkg",
                    "examples/indexed-monitor/stdio_chunks.c") if (r / rel).is_file()}
        for k, r in tools.items()}
    empty, report = base/"empty", base/"report"
    empty.touch()
    for groups, periods, order in [
        (args.groups, 8, "sorted"), (args.groups, 8, "reverse"),
        (max(10, args.groups//10), 64, "sorted")
    ]:
        stats = compare(tools, args.rounds, lambda repo: [
            native(repo, "volume-scale"), str(groups), str(periods), order], empty, report)
        actual = json.loads(report.read_bytes())
        def finding(group, prior, lost):
            return dict(group=group, observed=prior-lost, median=prior, mad=0, drop=lost, alert=True)
        # The generator removes one five-row group and shrinks the last by four.
        expected = dict(ready=True, history_size=periods, total=finding([], 5*groups, 9),
                        drops=[finding(["north","100000000"], 5, 5),
                               finding(["north",str(99999999+groups)], 5, 4)])
        assert actual == expected
        output["window"].append(dict(groups=groups, periods=periods, order=order, **stats))
        print("window", groups, periods, order, stats["medians"], file=sys.stderr)

    writer = host
    if args.baseline:
        spec = importlib.util.spec_from_file_location("old_index", tools["baseline"]/"scripts/indexed_monitor.py")
        writer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(writer)
    for groups, incident in [(1,False), (args.rows,False), (args.rows,True)]:
        db = base/f"sample-{groups}-{int(incident)}.db"
        setup(writer, db, args.rows, groups, incident)
        # Use the exact baseline tables on both sides. Install guard triggers
        # only in the candidate copy, outside the timed projection.
        guarded = db
        if args.baseline:
            guarded = db.with_suffix(".guard.db")
            with closing(writer.connect(db, create=False)) as original, closing(sqlite3.connect(guarded)) as copy:
                before = writer.audit(original)
                original.backup(copy)
            with closing(host.connect(guarded, create=False)) as copy:
                host.upgrade_guard(copy)
                assert host.audit(copy) == before
        request = base/"request"
        projection = compare(tools, args.rounds, lambda repo: [
            sys.executable, "-B", Path(__file__).resolve(), "--project", repo, guarded if repo == ROOT else db], empty, request)
        page = json.loads(request.read_bytes())["page"]
        assert all(not page[k] for k in ("rows", "links", "originals"))
        assert len(page["seen"]) == int(incident)
        stage = compare(tools, args.rounds, lambda repo: [
            native(repo, "indexed-monitor"), "--stdin"], request, report)
        result = json.loads(report.read_bytes())["report"]
        assert result["sample"]["total"] == args.rows and not result["evidence"]
        assert len(result["sample"]["partitions"]) == groups
        assert result["checked_rows"] == result["checked_links"] == 0
        output["index"].append(dict(rows=args.rows, groups=groups, prior_findings=int(incident),
            request_bytes=request.stat().st_size, result_bytes=report.stat().st_size,
            projection=projection, stage=stage))
        print("index", groups, incident, projection["medians"], stage["medians"], file=sys.stderr)
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--project"]:
        project(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--baseline", type=Path)
        parser.add_argument("--rows", type=int, default=10000)
        parser.add_argument("--groups", type=int, default=50000)
        parser.add_argument("--rounds", type=int, default=4)
        args = parser.parse_args()
        if not __debug__ or not hasattr(os, "wait4") or args.rounds < 1 or not 2 <= args.groups <= 1000000 or args.rows < 2:
            parser.error("Use macOS or Linux, 2..1000000 groups, at least 2 rows and positive rounds.")
        with tempfile.TemporaryDirectory() as tmp:
            evaluate(args, Path(tmp))
