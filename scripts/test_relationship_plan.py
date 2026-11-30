"""Compare the CLI's schedule with SQLite reachability and every FK error with an anti-join."""
import argparse
import csv
import json
import platform
import statistics
import time
import sqlite3
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ["site", "id", "area", "neighbor", "backup", "district", "parent", "self_id"]
BASE = 2**53 + 1


def fk(src, target, dest):
    return {"fields": src, "reference": {"resource": target, "fields": dest}}


def create(work, clusters, rows, db):
    resources = []
    db.execute("CREATE TABLE graph(src TEXT, dst TEXT)")
    for i in range(clusters * 3 + 2):
        name = f"r{i}"
        regular = i < clusters * 3
        neighbor = 3 * (i // 3) + (i + 1) % 3 if regular else i
        parent = max(0, i - 3)
        rules = []
        if regular:
            rules = [fk(["area", "neighbor"], f"r{neighbor}", ["site", "id"]),
                     fk(["backup", "district"], f"r{neighbor}", ["id", "site"])]
            if i >= 3:
                rules.append(fk(["parent"], f"r{parent}", ["id"]))
        else:
            # A disconnected singleton with a self-loop, and one isolated vertex.
            if i == clusters * 3:
                rules.append(fk(["self_id"], name, ["id"]))
        schema = {"fields": [{"name": field, "type": "integer"} for field in FIELDS],
                  "primaryKey": "id", "foreignKeys": rules}
        db.executemany("INSERT INTO graph VALUES (?,?)",
                       [(name, r["reference"]["resource"]) for r in rules])
        db.execute(f"CREATE TABLE {name} (" + ",".join(f"{f} INTEGER" for f in FIELDS) + ")")
        db.execute(f"CREATE INDEX lookup_{name} ON {name}(site,id)")
        db.execute(f"CREATE UNIQUE INDEX id_{name} ON {name}(id)")
        # A table-specific id range makes using the wrong target visible.
        # Different row counts also exercise the planner's cost model.
        count = rows + i % 5
        records = []
        with (work / (name + ".csv")).open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(FIELDS)
            for j in range(count):
                area = None if j % 13 == 0 else j % 7
                backup = BASE + 100000 * neighbor + j
                district = (j + int(j % 11 == 0)) % 7
                pid = BASE + 100000 * parent + j
                ident = BASE + 100000 * i + j
                row = [j % 7, ident, area, backup + int(j % 17 == 0), backup, district, pid, ident]
                records.append(row)
                writer.writerow([("0" + str(v)) if col == 3 and j % 8 == 0 else v
                                 for col, v in enumerate(row)])
        db.executemany(f"INSERT INTO {name} VALUES (?,?,?,?,?,?,?,?)", records)
        resources.append({"name": name, "path": name + ".csv", "schema": schema})
    resources.reverse()  # A valid schedule cannot depend on these arriving target-first.
    package = work / "datapackage.json"
    package.write_text(json.dumps({"resources": resources}))
    return package, resources


def cli(*args, code, root=ROOT):
    p = subprocess.run(["node", str(root / "scripts/cli.mjs"), *map(str, args)],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == code, (args, p.stdout[:500], p.stderr[:500])
    return json.loads(p.stdout)


def expected(db, resources):
    names = [r["name"] for r in resources]
    counts = {n: db.execute(f"SELECT count(*) FROM {n}").fetchone()[0] for n in names}
    old_indexes, groups, scans = set(), set(), set()
    failures, declarations = [], []
    probe_visits = 0
    for r in resources:
        src = r["name"]
        for edge in r["schema"]["foreignKeys"]:
            target, dest = edge["reference"]["resource"], tuple(edge["reference"]["fields"])
            fields = edge["fields"]
            old_indexes.add((target, dest))
            group = (target, tuple(sorted(dest)))
            groups.add(group)
            scans.add((src, group))
            probe_visits += counts[src]
            declarations.append((src, tuple(fields), target, dest))
            present = " AND ".join(f"s.{f} IS NOT NULL" for f in fields)
            pairing = " AND ".join(f"s.{f}=t.{g}" for f, g in zip(fields, dest))
            query = f"""SELECT s.rowid FROM {src} s WHERE {present} AND NOT EXISTS
                        (SELECT 1 FROM {target} t WHERE {pairing}) ORDER BY s.rowid"""
            for (row,) in db.execute(query):
                failures.append((src, ", ".join(fields), row, src + ".csv", row + 1, row + 1))
    visits = dict(indexes_built=len(groups), index_rows=sum(counts[n] for n, _ in groups),
                  source_rows=sum(counts[n] for n, _ in scans), probe_rows=probe_visits,
                  checked_rules=len(declarations), skipped_rules=0)
    baseline = dict(indexes=len(old_indexes), index_rows=sum(counts[n] for n, _ in old_indexes),
                    source_rows=probe_visits)
    return declarations, failures, visits, baseline


def check_stages(db, names, plan):
    reach = set(db.execute("""WITH RECURSIVE reach(src,dst) AS
        (SELECT src,dst FROM graph UNION SELECT r.src,g.dst FROM reach r JOIN graph g ON g.src=r.dst)
        SELECT src,dst FROM reach"""))
    stages = plan["stages"]
    assert sorted(n for s in stages for n in s["resources"]) == sorted(names)
    stage_for = {n: i for i, s in enumerate(stages) for n in s["resources"]}
    for n in names:
        stage = stages[stage_for[n]]
        component = {m for m in names if n == m or ((n, m) in reach and (m, n) in reach)}
        assert set(stage["resources"]) == component
        assert stage["cyclic"] == ((n, n) in reach)
    assert all(stage_for[dst] <= stage_for[src] for src, dst in reach)


def diagnostics(report):
    assert all(e["code"] == "foreign-key" for e in report["errors"])
    return [(e["resource"], e["field"], e["row"], e["source"]["path"],
             e["source"]["startLine"], e["source"]["endLine"]) for e in report["errors"]]


def compare_time(package, code, expected, baseline, runs):
    versions = [("0.16.0", baseline), ("0.17.0", ROOT)]
    measurements = {name: [] for name, _ in versions}
    for iteration in range(runs + 1):
        for name, root in (versions if iteration % 2 == 0 else reversed(versions)):
            start = time.perf_counter()
            report = cli("validate", package, code=code, root=root)
            elapsed = (time.perf_counter() - start) * 1000
            assert report == expected
            if iteration:
                measurements[name].append(round(elapsed, 2))
    return {"system": platform.platform(), "node": subprocess.check_output(["node", "-v"], text=True).strip(),
            "samples_ms": measurements, "median_ms": {k: statistics.median(v) for k, v in measurements.items()}}


def verify(work, clusters, rows, baseline_root, runs):
    with sqlite3.connect(":memory:") as db:
        package, resources = create(work, clusters, rows, db)
        names = [r["name"] for r in resources]
        declarations, failures, work_expected, baseline = expected(db, resources)
        plan = cli("plan", package, code=0)["plan"]
        check_stages(db, names, plan)
        rules = [(r["source"], tuple(r["fields"]), task["target"], tuple(r["referenceFields"]))
                 for task in plan["indexes"] for r in task["rules"]]
        assert sorted(rules) == sorted(declarations)
        assert (plan["relationshipCount"], plan["indexCount"]) == (len(rules), work_expected["indexes_built"])
        code = int(bool(failures))
        analyzed = cli("plan", package, "--analyze", code=code)
        assert analyzed["relationships"]["plan"] == plan
        actual = {k: int(v) for k, v in analyzed["relationships"]["actual"].items()}
        assert actual == work_expected, (actual, work_expected)
        counts_file = work / "counts.json"
        counts = {n: db.execute(f"SELECT count(*) FROM {n}").fetchone()[0] for n in names}
        counts_file.write_text(json.dumps(counts))
        estimate = cli("plan", package, "--counts", counts_file, code=0)["estimate"]
        assert {k: int(v) for k, v in estimate.items()} == actual
        counts_file.write_text(json.dumps({names[0]: -1}))
        assert not cli("plan", package, "--counts", counts_file, code=1)["ok"]
        assert diagnostics(analyzed) == failures
        ordinary = cli("validate", package, code=code)
        assert analyzed["errors"] == ordinary["errors"] and analyzed["resources"] == ordinary["resources"]
        if baseline_root:
            previous = cli("validate", package, code=code, root=baseline_root)
            assert previous == ordinary
        timing = compare_time(package, code, ordinary, baseline_root, runs) if runs else None
        # Field-invalid inputs suppress only incident edges; independent edges still run.
        damaged = work / "r0.csv"
        intact = damaged.read_bytes()
        damaged.write_bytes(intact + b"bad,1,2,3,4,5,6,7\n")
        partial = cli("plan", package, "--analyze", code=1)
        skipped = sum(s == "r0" or t == "r0" for s, _, t, _ in declarations)
        assert partial["relationships"]["actual"]["skipped_rules"] == skipped
        assert partial["relationships"]["actual"]["checked_rules"] == len(declarations)-skipped
        assert any(e["code"] == "type" and e["resource"] == "r0" for e in partial["errors"])
        if baseline_root:
            assert cli("validate", package, code=1, root=baseline_root)["errors"] == partial["errors"]
        damaged.unlink()
        assert cli("plan", package, code=0)["plan"] == plan  # Schema-only mode.
        return dict(resources=len(names), relationships=len(rules), components=len(plan["stages"]),
                    cyclic_components=sum(s["cyclic"] for s in plan["stages"]), errors=len(failures),
                    sqlite=sqlite3.sqlite_version, baseline_ordered_key_model=baseline,
                    actual=actual, baseline_diagnostics_compared=bool(baseline_root),
                    clusters=clusters, base_rows=rows, end_to_end=timing)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clusters", type=int, default=8)
    parser.add_argument("--rows", type=int, default=24)
    parser.add_argument("--baseline", type=Path, help="optional release-built 0.16.0 checkout")
    parser.add_argument("--timing-runs", type=int, default=0, help="alternating samples per release after warm-up")
    args = parser.parse_args()
    if args.timing_runs < 0 or (args.timing_runs and not args.baseline):
        parser.error("timing requires a baseline and nonnegative sample count")
    if not 1 <= args.clusters <= 200 or not 1 <= args.rows <= 5000:
        parser.error("use 1–200 clusters and 1–5000 rows per table")
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(verify(Path(tmp), args.clusters, args.rows, args.baseline, args.timing_runs), indent=2))
