"""Measure fresh processes on identical CSV orphan-row queries, verifying every row."""
import argparse
import csv
import hashlib
import json
import os
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = dict(line.split("==") for line in Path(__file__).with_name("requirements-same-task.txt")
            .read_text().splitlines() if line and not line.startswith("#"))
TOOLS = ("moonfriction", *PINS)
KEY = ["region", "sku"]


def digest(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def fixture(directory, size, seed, dirty):
    rng = random.Random(seed)
    regions = ["华北", "华,南", 'A"B', "west"]
    # Each SKU occurs in two regions. The other two regions exist for other SKUs.
    parents = [(regions[i % 4], f"{i // 2:08d}") for i in range(size // 4)]
    orders = parents + rng.choices(parents, k=size - len(parents))
    if dirty:
        for i, (region, sku) in enumerate(orders[len(parents):len(parents) + size // 100]):
            wrong_pair = (regions[(regions.index(region) + 2) % 4], sku)
            orders[len(parents) + i] = [wrong_pair, (region, str(int(sku))), ("west", "missing")][i % 3]
    rng.shuffle(parents)
    rng.shuffle(orders)
    resources = []
    for name, fields, data in [
        ("catalog", KEY, parents),
        ("orders", KEY + ["note"], ((*pair, '箱, "A"' if i % 7 == 0 else "ok")
                                    for i, pair in enumerate(orders))),
    ]:
        path = directory / f"{name}.csv"
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields)
            writer.writerows(data)
        schema = dict(fields=[dict(name=f, type="string") for f in fields])
        if name == "catalog":
            schema["primaryKey"] = KEY
        else:
            schema["foreignKeys"] = [dict(fields=KEY, reference=dict(resource="catalog", fields=KEY))]
        resources.append(dict(name=name, path=path.name, schema=schema))
    (directory / "datapackage.json").write_bytes(json.dumps(dict(resources=resources)).encode())


def oracle(directory, size):
    # Read the actual CSV files independently of the generator and all four implementations.
    def pairs(name, fields):
        with (directory / name).open(newline="", encoding="utf-8") as stream:
            reader = csv.reader(stream, strict=True)
            if next(reader) != fields:
                raise ValueError(f"Invalid header: {name}")
            for n, row in enumerate(reader, 2):
                if reader.line_num != n or len(row) != len(fields) or not all(row):
                    raise ValueError(f"Expected nonempty single-line fields in {name} at {n}")
                yield tuple(row[:2])

    parents = list(pairs("catalog.csv", KEY))
    index = set(parents)
    if len(parents) != size // 4 or len(index) != len(parents):
        raise ValueError("Expected one unique key per catalog row")
    n = 0
    hits = []
    for n, key in enumerate(pairs("orders.csv", KEY + ["note"]), 1):
        if key not in index:
            hits.append([n, *key])
    if n != size:
        raise ValueError("Unexpected order count")
    return hits


def moon_rows(result, size, code):
    report = result["report"]
    missing = report["missing_reference"]
    hits = [[e["lines"][0] - 1, *e["key"]] for e in missing["examples"]]
    if (not result["complete"] or result["ok"] != (not hits) or code != int(bool(hits))
            or report["master_rows"] != size // 4 or report["detail_rows"] != size
            or missing["count"] != len(hits) or report["matched"] + len(hits) != size
            or any(e["lines"][0] != e["lines"][1] for e in missing["examples"])
            or any(report[k]["count"] for k in ("empty_master", "duplicate_master",
                                                "ambiguous_reference", "empty_reference"))):
        raise ValueError("Unexpected, inconsistent or truncated reconciliation")
    return hits


def run(directory, name, size, native=None):
    is_moon = name in ("moonfriction", "native")
    if is_moon:
        command = [str(native)] if name == "native" else ["node", str(ROOT / "scripts/cli.mjs")]
        command += ["reconcile", "catalog.csv", "orders.csv",
                   "--key", "region", "region", "--key", "sku", "sku", "--max-examples", str(size)]
    else:
        command = [sys.executable, str(ROOT / "scripts/same_task_worker.py"), name, str(size)]
    env = dict(os.environ, POLARS_MAX_THREADS="1", PYTHONIOENCODING="utf-8")
    with tempfile.TemporaryFile() as out:
        start = time.perf_counter_ns()
        with subprocess.Popen(command, cwd=directory, env=env, stdout=out) as child:
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
        elapsed = time.perf_counter_ns() - start
        if child.returncode and not (is_moon and child.returncode == 1):
            raise subprocess.CalledProcessError(child.returncode, command)
        out.seek(0)
        data = json.load(out)
    hits = moon_rows(data, size, child.returncode) if is_moon else data
    rss = usage.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)
    return hits, dict(wall_ms=round(elapsed / 1e6, 3), peak_rss_mib=round(rss, 3))


def verify(name, hits, expected):
    if not isinstance(hits, list) or any(not isinstance(row, list) or len(row) != 3 or
                                         type(row[0]) is not int for row in hits):
        raise ValueError(f"{name}: malformed result")
    hits = sorted(hits)
    if hits != expected:
        first = next((i for i, (a, b) in enumerate(zip(hits, expected)) if a != b),
                     min(len(hits), len(expected)))
        raise ValueError(f"{name}: first difference at {first}: "
                         f"actual {hits[first:first+1]}, expected {expected[first:first+1]}")
    return digest(hits)


def measure(directory, size, dirty, args, offset):
    fixture(directory, size, args.seed, dirty)
    expected = oracle(directory, size)
    if len(expected) != (size // 100 if dirty else 0):
        raise ValueError("Injected count does not match independent CSV oracle")
    contract = dict(catalog_rows=size // 4, order_rows=size, seed=args.seed,
                    input_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(directory.iterdir())},
                    csv_bytes=sum(p.stat().st_size for p in directory.glob("*.csv")),
                    orphan_rows=len(expected), distinct_orphans=len({tuple(r[1:]) for r in expected}),
                    expected_sha256=digest(expected), verified_sha256={})
    if args.export_inputs:
        dest = args.export_inputs / directory.name
        shutil.copytree(directory, dest)
        (dest / "expected.json").write_text(json.dumps(expected, indent=2), encoding="utf-8")
    tools = TOOLS + (("native",) if args.native else ())
    rounds = []
    for i in range(args.repeats):
        start = (i + offset) % len(tools)
        samples = []
        for name in tools[start:] + tools[:start]:
            rows, sample = run(directory, name, size, args.native)
            contract["verified_sha256"][name] = verify(name, rows, expected)
            samples.append(dict(tool=name, **sample))
        rounds.append(samples)
    medians = {}
    for name in tools:
        samples = [s for group in rounds for s in group if s["tool"] == name]
        medians[name] = {k: round(statistics.median(s[k] for s in samples), 3)
                         for k in ("wall_ms", "peak_rss_mib")}
    return dict(contract=contract, rounds=rounds, medians=medians)


def benchmark(args):
    if sys.platform not in ("linux", "darwin"):
        raise RuntimeError("Peak RSS measurement requires Linux or macOS")
    packages = {p: version(p) for p in PINS}
    if packages != PINS:
        raise ValueError(f"Install {PINS}, got {packages}")
    reference = json.loads(args.check.read_text(encoding="utf-8")) if args.check else None
    if reference is not None and reference["packages"] != packages:
        raise ValueError("Peer package versions differ")
    release = re.search(r'^version = "([^"]+)"', (ROOT / "moon.mod").read_text(), re.M)[1]
    api = ROOT / "_build/js/release/build/src/api/api.js"
    fingerprint = hashlib.sha256(api.read_bytes()).hexdigest()
    extra = {}
    if args.native:
        args.native = args.native.resolve()
        extra["native_sha256"] = hashlib.sha256(args.native.read_bytes()).hexdigest()
    cases = {}
    with tempfile.TemporaryDirectory(prefix="same-task-") as tmp:
        for size in args.sizes:
            for dirty in (False, True):
                label = f"{size}-" + ("orphans" if dirty else "clean")
                directory = Path(tmp) / label
                directory.mkdir()
                case = measure(directory, size, dirty, args, len(cases))
                if reference is not None and case["contract"] != reference["cases"][label]["contract"]:
                    raise ValueError(f"{label}: input or output differs from recorded contract")
                cases[label] = case
    if fingerprint != hashlib.sha256(api.read_bytes()).hexdigest():
        raise ValueError("Built JS API changed during measurement")
    if args.native and hashlib.sha256(args.native.read_bytes()).hexdigest() != extra["native_sha256"]:
        raise ValueError("Native executable changed during measurement")
    return dict(**extra, moonfriction=release, api_sha256=fingerprint, packages=packages,
                repeats=args.repeats, platform=platform.platform(),
                python=platform.python_version(), machine=platform.machine(),
                node=subprocess.check_output(["node", "-v"], text=True).strip(), cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1024, 100000], help="Child row counts")
    parser.add_argument("--seed", type=int, default=38017)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--native", type=Path, help="Also run the native reconcile executable")
    parser.add_argument("--check", type=Path, help="Compare selected contracts, ignoring timings")
    parser.add_argument("--export-inputs", type=Path, help="Copy fixtures and expected rows for inspection")
    args = parser.parse_args()
    if args.repeats < 1 or min(args.sizes) < 600 or len(set(args.sizes)) != len(args.sizes):
        parser.error("Use positive repeats and distinct sizes of at least 600 orders")
    print(json.dumps(benchmark(args), indent=2))
