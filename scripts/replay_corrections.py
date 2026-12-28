"""Replay upstream corrections and a synthetic timetable against an independent SQLite database."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "examples/corrections"
LOCK = ROOT / "docs/benchmarks/corrections-0.45.2.json"
# Scope follows the upstream records or the synthetic scenario. Identical output from two
# implementations would otherwise also pass with an empty pair of inputs.
SCOPE = {
    # previous, current, added, removed, modified, modified cells
    "population": (182, 182, 0, 0, 182, 182),
    "timetable": (6, 3, 0, 3, 0, 0),
    "austria": (202, 213, 11, 0, 0, 0),
    "trade": (5, 5, 0, 0, 1, 2),
    "weather": (31, 31, 0, 0, 18, 18),
    "geography": (46, 46, 0, 0, 45, 90),
    "transit": (3, 3, 0, 0, 1, 2),
    "sports": (10, 10, 0, 0, 2, 2),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load(db, table, path, keys):
    with path.open(encoding="utf-8-sig", newline="") as f:
        records = csv.reader(f, strict=True)
        header = next(records)
        check(len(header) == len(set(header)) and keys, f"{path}: ambiguous header or key")
        db.execute(f"CREATE TABLE {table}(k TEXT PRIMARY KEY,lo INTEGER,hi INTEGER,body TEXT)")
        previous = records.line_num
        for cells in records:
            check(len(header) == len(cells), f"{path}: ragged record")
            body = dict(zip(header, cells))
            key = [body[k] for k in keys]
            check(all(key), "blank key")
            db.execute(f"INSERT INTO {table} VALUES (?,?,?,?)",
                       (json.dumps(key), previous+1, records.line_num, json.dumps(body)))
            previous = records.line_num
    return header


def sql_report(left, right, keys):
    db = sqlite3.connect(":memory:")
    try:
        fields = load(db, "old", left, keys)
        check(load(db, "new", right, keys) == fields, "different schemas")

        def only(a, b):
            return [dict(key=json.loads(k), lines=[lo, hi], values=json.loads(body))
                    for k, lo, hi, body in db.execute(
                        f"SELECT a.* FROM {a} a LEFT JOIN {b} b USING (k) WHERE b.k IS NULL")]

        changed = []
        for k, a, b, c, d, x, y in db.execute(
                "SELECT k,a.lo,a.hi,b.lo,b.hi,a.body,b.body FROM old a JOIN new b USING(k) WHERE a.body!=b.body"):
            old, new = json.loads(x), json.loads(y)
            edits = [dict(field=f, before=old[f], after=new[f]) for f in fields if old[f] != new[f]]
            changed.append(dict(key=json.loads(k), old_lines=[a, b], new_lines=[c, d], fields=edits))
        n, m, same = db.execute("""SELECT (SELECT COUNT(*) FROM old), (SELECT COUNT(*) FROM new),
            (SELECT COUNT(*) FROM old a JOIN new b USING(k) WHERE a.body=b.body)""").fetchone()
        return dict(old_rows=n, new_rows=m, added=only("new", "old"), removed=only("old", "new"),
                    changed=changed, unchanged=same, conflicts=[], columns_added=[], columns_removed=[])
    finally:
        db.close()


def canonical(r):
    for k in ("added", "removed", "changed"):
        r[k].sort(key=lambda x: x["key"])
    for row in r["changed"]:
        row["fields"].sort(key=lambda x: x["field"])
    return r


def verify(left, right, keys):
    sql = canonical(sql_report(left, right, keys))
    p = subprocess.run(["node", str(ROOT / "scripts/cli.mjs"), "csv", "diff", str(left), str(right),
                        *[arg for k in keys for arg in ("--key", k)]],
                       capture_output=True, check=True, timeout=60)
    result = json.loads(p.stdout)
    check(result["ok"] and result["complete"], "Incomplete CLI result")
    actual = canonical(result["report"])
    check(sql == actual, f"{left.parent.name} / {left.name} vs {right.name}: SQL mismatch")
    return actual


def run_case(name, online=False):
    folder = CASES / name
    meta = json.loads((folder / "case.json").read_bytes())
    kind = meta.get("kind", "retrospective")
    check(kind == ("synthetic" if name == "timetable" else "retrospective"), f"{name}: wrong source type")
    args = [sys.executable, str(folder / "rebuild.py")]
    if online and kind == "retrospective":
        args.append("--online")
    subprocess.run(args, check=True, stdout=sys.stderr)
    before, after = [folder / f"{s}.csv" for s in ("before", "after")]
    keys = meta["keys"]
    forward = verify(before, after, keys)
    check((forward["old_rows"], forward["new_rows"], len(forward["added"]), len(forward["removed"]),
           len(forward["changed"]), sum(len(x["fields"]) for x in forward["changed"])) == SCOPE[name],
          f"{name}: unreviewed correction scope")
    reverse = verify(after, before, keys)
    same = verify(after, after, keys)
    check(same["unchanged"] == forward["new_rows"], "after vs itself")
    check(reverse["added"] == forward["removed"] and reverse["removed"] == forward["added"], "reverse")
    digest = lambda path: sha256(path.read_bytes()).hexdigest()
    sources = [] if kind == "synthetic" else [meta["before_sha256"], meta["after_sha256"]]
    return dict(id=name, kind=kind, license=meta["license"], record_url=meta["record_url"],
                metadata_sha256=digest(folder/"case.json"), record_sha256=digest(folder/"record.txt"),
                before_sha256=digest(before), after_sha256=digest(after),
                source_sha256=sources, key=keys,
                comparison=forward, verified=["forward", "reverse", "corrected_control"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="also verify pinned upstream downloads")
    parser.add_argument("--case", choices=list(SCOPE))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--record", action="store_true", help="maintainers only: regenerate reference after review")
    args = parser.parse_args()
    if args.record and args.case:
        parser.error("--record needs the full suite")
    names = [args.case] if args.case else list(SCOPE)
    results = [run_case(k, args.online) for k in names]
    historical = sum(row["kind"] == "retrospective" for row in results)
    synthetic = len(results) - historical
    report = dict(format="moonfriction.corrections.v2", kind=results[0]["kind"] if args.case else "mixed", cases=results)
    if args.record:
        LOCK.write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())
    expected = json.loads(LOCK.read_bytes())
    check(expected["format"] == report["format"] and expected["kind"] == "mixed" and
          [r["id"] for r in expected["cases"]] == list(SCOPE) and
          [r for r in expected["cases"] if r["id"] in names] == results,
          "Pinned evidence changed. Inspect upstream records before accepting a new baseline.")
    if args.report:
        args.report.write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())
    print(f"{historical} historical, {synthetic} synthetic, {3*len(results)} CLI/SQLite comparisons verified")


if __name__ == "__main__":
    main()
