"""Fresh-process, same-input comparison for portable CSV and shard operations."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
import time

import benchmark_lineage
from test_native import reference

if not __debug__:
    raise RuntimeError("These benchmarks require assertions. Run without -O or PYTHONOPTIMIZE.")

ROOT = Path(__file__).resolve().parents[1]


def measure(command, work, status):
    # Linux wait4 can retain the Python parent's resident high-water mark
    # at fork. Launch the actual workload from a small, fresh time process.
    # Keep time outside stderr so expected validation failures stay readable.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err, tempfile.TemporaryDirectory() as measurement:
        rss_file = Path(measurement) / "peak-kib"
        linux = sys.platform == "linux"
        if linux:
            command = ["/usr/bin/time", "-q", "-f", "%M", "-o", rss_file, "--", *command]
        begin = time.perf_counter_ns()
        process = subprocess.Popen(command, stdout=out, stderr=err, cwd=work)
        _, result, usage = os.wait4(process.pid, 0)
        elapsed = (time.perf_counter_ns()-begin) / 1e6
        process.returncode = os.waitstatus_to_exitcode(result)
        err.seek(0)
        out.seek(0)
        if process.returncode != status:
            raise RuntimeError((command, process.returncode, err.read(500), out.read(500)))
        if linux:
            rss = int(rss_file.read_text().strip()) / 1024
            if rss <= 0:
                raise RuntimeError("GNU time did not report peak RSS")
        else:
            rss = usage.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)
        return json.load(out), dict(ms=round(elapsed, 3), rss_mib=round(rss, 3))


def run(exe, size, chunks, rounds):
    with tempfile.TemporaryDirectory(prefix="mf-bench-") as td:
        root = Path(td)
        benchmark_lineage.generate(root, size)
        # The same CSV also supplies the cross-period diff workload, with
        # only the quote on the first physical multiline record edited.
        old = (root / "orders.csv").read_bytes()
        (root / "orders2.csv").write_bytes(old.replace(b",001,10,", b",001,15,", 1))
        entries = {}
        folder = root / "data"
        folder.mkdir()
        for i in range(chunks):
            name = f"s{i % 32:02d}/batch-{i:06d}"
            path = folder / name
            path.parent.mkdir(exist_ok=True)
            content = (i.to_bytes(4, "big") * 8192)
            path.write_bytes(content)
            entries[name] = sha256(content).hexdigest()
        first = reference(entries, 1)
        edits = {}
        for name in sorted(entries)[::max(chunks // 4, 1)][:4]:
            data = b"changed!" + (folder / name).read_bytes()[8:]
            edits[name] = data
        change = [(k, sha256(v).hexdigest()) for k, v in edits.items()]
        (root / "edits.json").write_text(json.dumps({"base": first[1], "files": change}))
        revised = reference({**entries, **dict(change)}, 2)
        with sqlite3.connect(":memory:") as db:
            for table in ["orders", "prior", "today", "invoices"]:
                cols = {"orders": "id,region,product,quote", "invoices": "inv,ord,total"}.get(table, "city,sku,price")
                benchmark_lineage.load(db, root, table, cols)
            db.execute("""CREATE TEMP TABLE stale AS
                          SELECT o.id, o.lo, o.hi, a.city, a.sku FROM orders o
                          JOIN today a ON a.city=o.region AND a.sku=o.product
                          JOIN prior b ON a.city=b.city AND a.sku=b.sku
                          WHERE o.quote=b.price AND a.price<>o.quote""")
            stale = db.execute("SELECT id, lo, hi, city, sku FROM stale").fetchall()
            bills = db.execute("""SELECT i.inv, i.lo, i.hi, o.id, o.city, o.sku
                                  FROM invoices i JOIN stale o ON i.ord=o.id""").fetchall()
        expected = Counter()
        for order, lo, hi, city, sku in stale:
            path = (("catalog", city, sku), ("orders", order))
            expected["direct_mismatch", 1, lo, hi, path] += 1
        # Each invoice is reachable from both the order and the changed catalog entry.
        for invoice, lo, hi, order, city, sku in bills:
            path = (("catalog", city, sku), ("orders", order), ("invoices", invoice))
            expected["potential_downstream", 1, lo, hi, path[1:]] += 1
            expected["potential_downstream", 2, lo, hi, path] += 1
        measurements = {}
        signature = {}
        def pair(task, index, args, status, *, shard=False):
            results = {}
            hosts = ["native", "node"] if index % 2 == 0 else ["node", "native"]
            for name in hosts:
                program = ([exe, "shards" if shard else "csv"] if name == "native" else
                           ["node", ROOT / "scripts" / ("shard-integrity.mjs" if shard else "cli.mjs")])
                if name == "node" and not shard:
                    program.append("csv")
                actual, stats = measure([*program, *args(name)], root, status)
                bucket = measurements.setdefault(task, {}).setdefault(name, [])
                bucket.append(stats)
                results[name] = actual
            if shard:
                keys = ["count", "checkedFiles", "checkedBytes", "changedFiles", "root", "revision", "receipt", "coverage"]
                assert all(results["native"][k] == results["node"][k] for k in keys)
                profile = {k: results["native"][k] for k in keys}
            else:
                assert results["native"] == results["node"]
                profile = results["native"]["report"]
            stamp = sha256(json.dumps(profile, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            assert stamp == signature.setdefault(task, stamp)
            return profile

        for i in range(rounds):
            result = pair("diff", i, lambda _: ["diff", "orders.csv", "orders2.csv", "--key", "id"], 0)
            assert result["unchanged"] == size-1 and result["changed"][0]["new_lines"] == [2, 3]
            assert result["changed"][0]["fields"] == [dict(field="quote", before="10", after="15")]
            report = pair("lineage", i, lambda _: ["lineage", "plan.json"], 1)
            actual = Counter()
            for origin in report["roots"]:
                for target in origin["affected"]:
                    indices = [step["cell"] for step in target["path"]]
                    assert len(indices) == target["hops"] + 1
                    assert all(type(index) is int and 0 <= index < len(report["cells"]) for index in indices)
                    assert indices[0] == origin["cell"] and indices[-1] == target["target"]
                    records = [report["cells"][index]["record"] for index in indices]
                    path = tuple((record["table"], *record["key"]) for record in records)
                    assert records[-1]["old_lines"] == records[-1]["new_lines"], records[-1]
                    lo, hi = records[-1]["new_lines"]
                    actual[target["kind"], target["hops"], lo, hi, path] += 1
            assert actual == expected, (expected - actual, actual - expected)
            for path in edits:
                index = int(path.split("-")[-1])
                (folder / path).write_bytes(index.to_bytes(4, "big") * 8192)
            files = {"native": f"base-{i}.json", "node": f"db-{i}.sqlite"}
            new = f"next-{i}.json"
            build = pair("build", i, lambda h: ["build", "data", files[h]], 0, shard=True)
            assert (build["root"], build["receipt"]) == first
            for path, data in edits.items():
                (folder / path).write_bytes(data)
            update = pair("update", i, lambda h: ["update", "data", files[h], "--trusted-changes", "edits.json"] +
                          (["--out", new] if h == "native" else []), 0, shard=True)
            assert (update["root"], update["receipt"]) == revised and update["checkedFiles"] == len(edits)
            verify = pair("verify", i, lambda h: ["verify", "data", new if h == "native" else files[h],
                                                  "--expect", revised[1]], 0, shard=True)
            assert verify["receipt"] == revised[1] and verify["checkedFiles"] == chunks
        return {"platform": platform.system() + "-" + platform.machine(), "rounds": rounds,
                "version": subprocess.check_output([exe, "--version"]).decode().strip(),
                "toolchain": subprocess.check_output(["moonc", "-v"]).decode().splitlines()[0],
                "node": subprocess.check_output(["node", "-v"]).decode().strip(),
                "rows": size, "order_csv_sha256": sha256(old).hexdigest(),
                "order_csv_bytes": len(old), "stale": len(stale), "invoices": len(bills),
                "shards": chunks, "delivery_bytes": verify["checkedBytes"],
                "edited_bytes": update["checkedBytes"], "fingerprints": signature,
                "median": {task: {name: {metric: median(r[metric] for r in rows)
                                          for metric in ("ms", "rss_mib")}
                                  for name, rows in hosts.items()} for task, hosts in measurements.items()},
                "measurements": measurements}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=10000)
    parser.add_argument("--shards", type=int, default=128)
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args()
    if not hasattr(os, "wait4") or not 128 <= args.rows <= 200000 or not 4 <= args.shards <= 100000 or not 1 <= args.rounds <= 25:
        parser.error("Use macOS/Linux with 128..200000 orders, 4..100000 shards and 1..25 rounds")
    print(json.dumps(run(args.binary.resolve(), args.rows, args.shards, args.rounds), indent=2))
