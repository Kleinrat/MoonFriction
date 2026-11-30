"""Measure release-built package validation and check every foreign-key diagnostic against SQLite."""
import argparse
import csv
import json
import platform
import sqlite3
import statistics
import subprocess
import tempfile
import time
from itertools import zip_longest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_table(directory, name, rows):
    with (directory / (name + ".csv")).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["region", "sku"])
        writer.writerows(rows)


def fixture(directory, count):
    # All identifiers exceed binary64's consecutive-integer range, but fit SQLite INTEGER.
    first = 2**53
    catalog = [(str(i % 17), str(first + i)) for i in range(count)]
    sources = {}
    for name, stride in [("orders", 1), ("shipments", 3)]:
        rows = []
        for i in range(count):
            region, sku = catalog[(count - 1 - i * stride) % count]
            if i % 97 == 0:
                region = "unknown"
            elif i % 89 == 0:
                # Both components exist individually, but this pair does not.
                region = str((int(region) + 1) % 17)
            elif i % 113 == 0:
                region = None
            elif i % 7 == 0:
                sku = "0" + sku
            rows.append((region, sku))
        sources[name] = rows

    fields = [{"name": "region", "type": "string"}, {"name": "sku", "type": "integer"}]
    resources = []
    with sqlite3.connect(":memory:") as db:
        db.execute("create table catalog(region text, sku integer, primary key(region,sku))")
        db.executemany("insert into catalog values (?,?)", catalog)
        oracle = []
        for name, rows in [("catalog", catalog), *sources.items()]:
            write_table(directory, name, rows)
            schema = {"fields": fields}
            if name == "catalog":
                schema["primaryKey"] = ["region", "sku"]
            else:
                schema["foreignKeys"] = [{"fields": ["region", "sku"], "reference":
                    {"resource": "catalog", "fields": ["region", "sku"]}}]
                db.execute("create table input(region text, sku integer)")
                db.executemany("insert into input values (?,?)", rows)
                orphan_rows = db.execute("""
                    select i.rowid from input i where i.region is not null and i.sku is not null
                    and not exists (select 1 from catalog c where c.region=i.region and c.sku=i.sku)
                    order by i.rowid""")
                oracle.extend((name, row, "foreign-key", "region, sku") for row, in orphan_rows)
                db.execute("drop table input")
            resources.append({"name": name, "path": name + ".csv", "schema": schema})
    manifest = directory / "datapackage.json"
    manifest.write_text(json.dumps({"resources": resources}), encoding="utf-8")
    return manifest, oracle


def measure(root, manifest, oracle):
    start = time.perf_counter_ns()
    completed = subprocess.run(["node", str(root / "scripts/cli.mjs"), "validate", str(manifest)],
                               capture_output=True, text=True, timeout=120)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    if completed.returncode != int(bool(oracle)):
        raise RuntimeError(completed.stderr or completed.stdout[:600])
    result = json.loads(completed.stdout)
    errors = [(e["resource"], e["row"], e["code"], e["field"]) for e in result["errors"]]
    if errors != oracle or result["ok"] != (not oracle):
        difference = next(((ref, got) for ref, got in zip_longest(oracle, errors) if ref != got), None)
        raise ValueError(f"SQLite expected {len(oracle)} errors, validator reported {len(errors)}; "
                         f"first differing pair (expected, actual): {difference}")
    return elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="separate release-built MoonFriction checkout")
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 4000, 8000])
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if min(args.sizes) < 1 or args.repeat < 1:
        parser.error("sizes and repeat must be positive")
    roots = {"current": ROOT}
    if args.baseline:
        roots["baseline"] = args.baseline.resolve()
    output = {"platform": platform.platform(), "node": subprocess.check_output(
        ["node", "--version"], text=True).strip(), "sqlite": sqlite3.sqlite_version, "results": []}
    with tempfile.TemporaryDirectory() as directory:
        for count in args.sizes:
            manifest, oracle = fixture(Path(directory), count)
            timings = {name: [] for name in roots}
            for i in range(args.repeat + 1):
                order = list(roots) if i % 2 == 0 else list(reversed(roots))
                for name in order:
                    elapsed = measure(roots[name], manifest, oracle)
                    if i:
                        timings[name].append(round(elapsed, 2))
            output["results"].append({"reference_rows": count, "source_rows": count*2,
                "errors": len(oracle), "milliseconds": timings,
                "median_ms": {name: statistics.median(values) for name, values in timings.items()}})
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
