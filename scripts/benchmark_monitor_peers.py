"""Compare four offline diagnostics against a seeded, labelled delivery stream."""
import argparse
import csv
import hashlib
import json
from importlib.metadata import version
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PINS = {"csv-diff": "1.2", "dictdiffer": "0.9.0", "duckdb": "1.3.2", "frictionless": "5.21.0"}
HEADERS = {"products": ["region", "sku", "memo"], "orders": ["oid", "region", "sku", "memo"],
           "parcels": ["pid", "oid", "memo"]}
CONTRACT = ("missing", "direct", "downstream", "physical", "volume", "status", "previous", "resolved")
SCOPES = {"csv-diff": ("missing",), "frictionless": ("direct",),
          "duckdb+python": CONTRACT, "moonfriction": CONTRACT}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_csv(path, header, rows):
    # Measure spans while emitting known rows, independently of any CSV reader.
    spans = {}
    start = 2
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(header)
        for row in rows:
            writer.writerow(row)
            end = start + row[-1].count("\n")
            spans[row[:-1]] = (start, end)
            start = end + 1
    return spans


def fixture(work, seed, per_region):
    rng = random.Random(seed)
    ids = [f"{n:06d}" for n in range(per_region)]
    base = [(region, sku) for region in ("north", "south") for sku in ids]
    x, y, z = rng.sample(ids, 3)
    a, b, unused = ("north", x), ("south", y), ("north", z)
    # Each referenced product has two orders; each order has two parcels.
    orders = {key: [f"O{i}-{j}" for j in range(2)] for i, key in enumerate(base) if key != unused}
    parcels = {oid: [f"P{oid}-{j}" for j in range(2)] for group in orders.values() for oid in group}
    # Labels and baseline indices are fixed by the experiment, never inferred from tool output.
    cases = [
        (1, 0, [], False, "warming_up", 0),
        (2, 0, [], False, "warming_up", 0),
        (3, 0, [], False, "warming_up", 1),
        (4, 0, [a, b], False, "alert", 2),
        (4, 1, [b], False, "partial_recovery", 2),
        (4, 2, [], False, "recovered", 2),
        (5, 0, [a, b], True, "recurring", 5),
        (5, 1, [], False, "recovered", 5),
        (6, 0, [unused], True, "alert", 7),
        (6, 1, [], False, "recovered", 7),
        (7, 0, [], False, "normal", 9),
    ]
    plan = dict(tables=[dict(name=t, keys=h[:2 if t == "products" else 1]) for t, h in HEADERS.items()],
                relationships=[dict(parent="products", child="orders", references=["region", "sku"]),
                               dict(parent="orders", child="parcels", references=["oid"])],
                groups=["region"], cycle="all", identity="stable", window=4, min_history=3,
                min_drop=1, mad_multiplier=3, snapshots=[])

    def incidents(key):
        return [("missing", *key)] + [("reference", oid) for oid in orders.get(key, [])]

    repairs = {
        (4, 1): incidents(a) + [("volume", "north")],
        (4, 2): incidents(b) + [("volume", "south"), ("volume", "total")],
        (5, 1): incidents(a) + incidents(b),
        (6, 1): incidents(unused),
    }
    spans, labels, counts = [], [], []
    for i, (day, revision, omitted, swap, status, before) in enumerate(cases):
        products = [k for k in base if k not in omitted]
        if swap:
            products.extend((reg, "X" + sku) for reg, sku in omitted)
        data = dict(products=products,
                    orders=[(oid, *k) for k in orders for oid in orders[k]],
                    parcels=[(pid, oid) for oid in parcels for pid in parcels[oid]])
        counts.append(sum(map(len, data.values())))
        files, positions = {}, {}
        for table, rows in data.items():
            rng.shuffle(rows)
            files[table] = f"{i}-{table}.csv"
            contents = ((*r, '箱, "A"\r\n第二行' if j % 13 == 0 or r[:2] == a or
                         r[0] in orders[a] else f"note {i}") for j, r in enumerate(rows))
            positions[table] = write_csv(work / files[table], HEADERS[table], contents)
        spans.append(positions)
        plan["snapshots"].append(dict(date=f"2026-12-{day:02d}", revision=revision, files=files))
        direct = [(*k, oid) for k in omitted for oid in orders.get(k, [])]
        downstream = [(*d, pid) for d in direct for pid in parcels[d[2]]]
        lines = [("products", *k, *spans[before]["products"][k]) for k in omitted]
        lines += [("orders", oid, *positions["orders"][oid, reg, sku]) for reg, sku, oid in direct]
        lines += [("parcels", pid, *positions["parcels"][pid, oid]) for _, _, oid, pid in downstream]
        previous = []
        if day == 5 and revision == 0:
            for key, last in [(a, "2026-12-04#0"), (b, "2026-12-04#1")]:
                previous.extend((*issue, last) for issue in incidents(key))
        volume = [] if swap or not omitted else ["total"] + [k[0] for k in omitted]
        labels.append(dict(missing=omitted, direct=direct, downstream=downstream, physical=lines,
                           volume=volume, status=status, previous=previous,
                           resolved=repairs.get((day, revision), [])))
    (work / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return plan, labels, counts


def keyed(plan):
    from csv_diff import compare

    def index(frame):
        with open(frame["files"]["products"], newline="", encoding="utf-8") as f:
            return {(r["region"], r["sku"]): r for r in csv.DictReader(f)}

    # A fixed complete reference is enough because the accepted key set never changes.
    baseline = index(plan["snapshots"][0])
    for frame in plan["snapshots"]:
        delta = compare(baseline, index(frame))
        yield dict(missing=[(r["region"], r["sku"]) for r in delta["removed"]])


def package(plan):
    from frictionless import Package
    keys = {t["name"]: t["keys"] for t in plan["tables"]}
    for frame in plan["snapshots"]:
        resources = []
        for name, fields in HEADERS.items():
            schema = dict(fields=[dict(name=f, type="string") for f in fields], primaryKey=keys[name])
            for rel in plan["relationships"]:
                if rel["child"] == name:
                    parent = rel["parent"]
                    schema["foreignKeys"] = [dict(fields=rel["references"],
                                                  reference=dict(resource=parent, fields=keys[parent]))]
            resources.append(dict(name=name, path=frame["files"][name], schema=schema))
        report = Package.from_descriptor(dict(resources=resources), basepath=".").validate()
        direct = []
        for task in report.tasks:
            for error in task.errors:
                if (task.name, error.type) != ("orders", "foreign-key"):
                    raise ValueError(error.to_descriptor())
                oid, reg, sku, _ = error.cells
                direct.append((reg, sku, oid))
        if len(report.tasks) != 3 or report.errors or report.valid != (not direct):
            raise ValueError(report.to_descriptor())
        yield dict(direct=direct)


def line_index(name, size):
    with open(name, newline="", encoding="utf-8") as f:
        rows = csv.reader(f, strict=True)
        next(rows)
        out = {}
        while True:
            start = rows.line_num + 1
            row = next(rows, None)
            if row is None:
                return out
            out[tuple(row[:size])] = start, rows.line_num


def sql(plan):
    import duckdb
    db = duckdb.connect(config={"threads": 1})
    accepted, active, last = [], set(), {}
    for frame in plan["snapshots"]:
        files = frame["files"]
        for table, name in files.items():
            db.execute(f"""CREATE OR REPLACE TABLE {table} AS
                        SELECT * FROM read_csv(?, header=true, all_varchar=true)""", [name])
        if not accepted:
            db.execute("CREATE TABLE baseline AS SELECT * FROM products")
        missing = db.execute("SELECT region,sku FROM baseline ANTI JOIN products USING(region,sku)").fetchall()
        direct = db.execute("SELECT region,sku,oid FROM orders ANTI JOIN products USING(region,sku)").fetchall()
        downstream = db.execute("""
            SELECT region,sku,oid,pid FROM
              (SELECT * FROM orders ANTI JOIN products USING(region,sku)) JOIN parcels USING(oid)
        """).fetchall()
        physical = []
        if missing:
            for table, path, keys, size in [
                ("products", accepted[-1], missing, 2),
                ("orders", files["orders"], [(r[2],) for r in direct], 1),
                ("parcels", files["parcels"], [(r[3],) for r in downstream], 1),
            ]:
                lines = line_index(path, size)
                physical.extend((table, *k, *lines[k]) for k in keys)
        # All accepted counts are identical (MAD=0); one accepted baseline suffices.
        ready = len(accepted) >= plan["min_history"]
        volume = []
        if ready:
            volume = [k for k, in db.execute("""
                SELECT coalesce(region,'total') FROM
                (SELECT region,1 AS delta FROM baseline UNION ALL SELECT region,-1 FROM products)
                GROUP BY GROUPING SETS ((region),()) HAVING sum(delta) >= ?
            """, [plan["min_drop"]]).fetchall()]
        issues = ({("missing", *k) for k in missing} | {("reference", r[2]) for r in direct}
                  | {("volume", g) for g in volume})
        previous = [(*k, last[k]) for k in issues - active if k in last]
        if not issues:
            status = "recovered" if active else ("normal" if ready else "warming_up")
            db.execute("CREATE OR REPLACE TABLE baseline AS SELECT * FROM products")
            accepted.append(files["products"])
        elif previous:
            status = "recurring"
        else:
            status = "partial_recovery" if issues < active else "alert"
        resolved = list(active - issues)
        last.update(dict.fromkeys(issues, f"{frame['date']}#{frame['revision']}"))
        active = issues
        yield dict(missing=missing, direct=direct, downstream=downstream, physical=physical,
                   volume=volume, status=status, previous=previous, resolved=resolved)
    db.close()


def issue_id(issue):
    if issue[0] == "volume_total":
        return ("volume", "total")
    if issue[0] == "volume_group":
        return ("volume", *issue[1])
    if issue[0] == "missing" or issue[:2] == ["reference", 0]:
        return (issue[0], *issue[-1])
    raise ValueError(f"Unexpected issue {issue}")


def monitor(report, plan):
    if not report["complete"] or not report["ok"] or report["mode"] != "external":
        raise ValueError("Expected complete external replay ending with all issues repaired")
    for i, r in enumerate(report["timeline"]):
        frame = plan["snapshots"][i]
        if r["examples_truncated"] or r["delivery"] != f"{frame['date']}#{frame['revision']}":
            raise ValueError("Unscorable truncated output or wrong delivery")
        missing = [m["key"] for m in r["missing"]]
        physical = [("products", *m["key"], *m["old_lines"]) for m in r["missing"]]
        direct = [(*f["new_reference"], *f["key"]) for f in r["relationships"][0]["findings"]]
        downstream = []
        for tree in r["affected"]:
            for hit in tree["affected"]:
                target = hit["target"]
                physical.append((target["table"], *target["key"], *target["new_lines"]))
                if hit["kind"] == "potential_downstream":
                    root, order, parcel = hit["path"]
                    downstream.append((*root["record"]["key"], *order["record"]["key"],
                                       *parcel["record"]["key"]))
        volume = [d["group"][0] for d in r["volume"]["drops"]]
        if r["volume"].get("total", {}).get("alert"):
            volume.append("total")
        previous = [(*issue_id(e["issue"]), e["previous"]) for e in r["recurring"]]
        resolved = [issue_id(issue) for issue in r["resolved"]]
        if (len(missing), len(direct), len(direct) + len(downstream), len(previous), len(resolved)) != (
                r["counts"]["missing"], r["relationships"][0]["unresolved_count"],
                r["counts"]["affected_pairs"], r["counts"]["recurring"], r["counts"]["resolved"]):
            raise ValueError("Summary and detail counts disagree")
        yield dict(missing=missing, direct=direct, downstream=downstream, physical=physical,
                   volume=volume, status=r["status"], previous=previous, resolved=resolved)


def run(work, name, plan):
    if name == "moonfriction":
        command = ["node", str(ROOT / "scripts/cli.mjs"), "csv", "monitor", "plan.json",
                   "--external", "--memory-mib", "16"]
    else:
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", name]
    with tempfile.TemporaryFile() as out:
        start = time.perf_counter()
        with subprocess.Popen(command, cwd=work, stdout=out) as child:
            _, code, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(code)
            if child.returncode:
                raise subprocess.CalledProcessError(child.returncode, command)
        seconds = time.perf_counter() - start
        out.seek(0)
        result = json.load(out)
    rss = usage.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)
    if name == "moonfriction":
        result = list(monitor(result, plan))
    return result, round(seconds, 4), round(rss, 2)


def normalize(rows, fields):
    # Preserve duplicates, ignore only set ordering and tuple/list encoding.
    return [{k: r[k] if k == "status" else sorted(r[k]) for k in fields}
            for r in json.loads(json.dumps(rows))]


def verify(name, result, labels):
    scope = SCOPES[name]
    actual, expected = normalize(result, scope), normalize(labels, scope)
    if len(actual) != len(expected):
        raise ValueError(f"{name}: wrong delivery count")
    for n, (row, label) in enumerate(zip(actual, expected), 1):
        for k in scope:
            if row[k] != label[k]:
                raise ValueError(f"{name} delivery {n}, {k}: expected {label[k]}, got {row[k]}")
    return digest(actual)


def benchmark(args):
    if sys.platform not in ("linux", "darwin"):
        raise RuntimeError("Resource measurements require Linux or macOS")
    versions = {p: version(p) for p in PINS}
    if versions != PINS:
        raise ValueError(f"Install {PINS}; found {versions}")
    with tempfile.TemporaryDirectory(prefix="monitor-peers-") as tmp:
        work = Path(tmp)
        plan, labels, counts = fixture(work, args.seed, args.per_region)
        if args.export_inputs:
            shutil.copytree(work, args.export_inputs)
        hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in work.iterdir()}
        contract = dict(seed=args.seed, products_per_region=args.per_region, packages=versions,
                        inputs_sha256=digest(hashes), rows_by_delivery=counts,
                        deliveries=[f"{f['date']}#{f['revision']}" for f in plan["snapshots"]],
                        labels=normalize(labels, CONTRACT), peers={})
        measurements = {p: {"seconds": [], "peak_rss_mib": []} for p in SCOPES}
        for i in range(args.repeats):
            names = list(SCOPES)
            offset = i % len(names)
            for name in names[offset:] + names[:offset]:
                result, seconds, rss = run(work, name, plan)
                signature = verify(name, result, labels)
                contract["peers"][name] = dict(fields=list(SCOPES[name]), verified_sha256=signature)
                measurements[name]["seconds"].append(seconds)
                measurements[name]["peak_rss_mib"].append(rss)
        for values in measurements.values():
            values["median_seconds"] = round(statistics.median(values["seconds"]), 4)
        if args.check and json.loads(args.check.read_text(encoding="utf-8"))["contract"] != contract:
            raise ValueError("Input, labels, peer versions or results differ from saved contract")
        return dict(contract=contract, measurements=measurements, repeats=args.repeats,
                    machine=platform.machine(), os=platform.system(), python=platform.python_version(),
                    node=subprocess.check_output(["node", "-v"], text=True).strip(),
                    csv_bytes=sum(f.stat().st_size for f in work.glob("*.csv")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=35129)
    parser.add_argument("--per-region", type=int, default=256)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--export-inputs", type=Path, help="Copy the plan and 33 CSVs to a new directory")
    parser.add_argument("--check", type=Path, help="Require equality with a saved semantic contract")
    workers = {"csv-diff": keyed, "frictionless": package, "duckdb+python": sql}
    parser.add_argument("--worker", choices=workers, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(list(workers[args.worker](json.loads(Path("plan.json").read_text())))))
    elif args.repeats < 1 or args.per_region < 3:
        parser.error("Use at least one repeat and three products per region")
    else:
        print(json.dumps(benchmark(args), indent=2))
