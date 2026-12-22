"""Replay CSV snapshot cases through the shipped CLI, with an independent SQLite comparison."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/csv-versions"


def run(cli, operation, *args, status=0):
    process = subprocess.run(["node", str(cli), "csv", operation, *map(str, args)],
                             capture_output=True, encoding="utf-8")
    assert process.returncode == status, (process.returncode, status, process.stdout[:500], process.stderr)
    payload = json.loads(process.stderr if status == 2 else process.stdout)
    assert payload["complete"] == (status != 2)
    assert payload["ok"] == (status == 0)
    return payload if status == 2 else payload["report"]


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def replay(cli, work, run=run):
    old, new, orders, current = [EXAMPLE / f"{name}.csv" for name in
                                 ("old-products", "new-products", "old-orders", "new-orders")]
    shuffled = work / "shuffled.csv"
    shuffled.write_text("name,sku\nNotebook,002\nPen,1\nBook,001\n", encoding="utf-8")
    clean = run(cli, "diff", old, shuffled, "--key", "sku")
    assert clean["unchanged"] == 3 and all(not clean[k] for k in ("added", "removed", "changed", "conflicts"))

    diff = run(cli, "diff", old, new, "--key", "sku")
    assert [(r["key"], r["lines"]) for r in diff["removed"]] == [(["001"], [2, 2])]
    assert diff["added"] == diff["conflicts"] == [] and diff["unchanged"] == 1
    assert diff["changed"] == [{"key": ["1"], "old_lines": [3, 3], "new_lines": [2, 3],
                                "fields": [{"field": "name", "before": "Pen", "after": "Blue\npen"}]}]

    options = ("--parent-key", "sku", "--child-key", "order_id", "--ref", "product")
    impact = run(cli, "impact", old, new, orders, current, *options, status=1)
    reasons = {row["key"][0]: row["reason"] for row in impact["findings"]}
    assert reasons == {"A": "target_removed", "B": "reference_changed", "D": "source_added"}
    assert not impact["child_conflicts"] and not impact["parent_conflicts"]
    a, = [r for r in impact["findings"] if r["key"] == ["A"]]
    assert (a["old_child_lines"], a["new_child_lines"], a["old_parent_lines"]) == ([2, 2], [3, 3], [[2, 2]])
    with sqlite3.connect(":memory:") as db:
        for name, file, key, value in (("p0", old, "sku", "name"), ("p1", new, "sku", "name"),
                                       ("c0", orders, "order_id", "product"), ("c1", current, "order_id", "product")):
            db.execute(f"CREATE TABLE {name}(k TEXT PRIMARY KEY, v TEXT)")
            db.executemany(f"INSERT INTO {name} VALUES (?,?)", [(r[key], r[value]) for r in read_rows(file)])
        missing = db.execute("SELECT c1.k FROM c1 LEFT JOIN p1 ON p1.k=c1.v WHERE p1.k IS NULL").fetchall()
        deleted = db.execute("""SELECT c1.k FROM c1 JOIN c0 ON c0.k=c1.k AND c0.v=c1.v
                                JOIN p0 ON p0.k=c0.v LEFT JOIN p1 ON p1.k=c1.v WHERE p1.k IS NULL""").fetchall()
        assert set(reasons) == {r[0] for r in missing}
        assert {r[0] for r in deleted} == {key for key, reason in reasons.items() if reason == "target_removed"}

    dup = work / "duplicate.csv"
    dup.write_text('sku,name\n001,Book\n001,"Rare\nbook"\n1,Pen\n002,Notebook\n', encoding="utf-8")
    conflict = run(cli, "diff", old, dup, "--key", "sku", status=1)
    assert conflict["conflicts"] == [{"key": ["001"], "reason": "duplicate_key",
                                      "old_lines": [[2, 2]], "new_lines": [[2, 2], [3, 4]]}]
    assert conflict["changed"] == conflict["removed"] == conflict["added"] == []
    ambiguous = run(cli, "impact", old, dup, orders, orders, *options, status=1)
    assert [r["reason"] for r in ambiguous["findings"]] == ["ambiguous_target"]
    assert ambiguous["parent_conflicts"] == conflict["conflicts"]
    assert run(cli, "impact", old, old, orders, orders, *options)["findings"] == []
    run(cli, "diff", old, new, "--key", "unknown", status=2)
    return {"reordered_rows_unchanged": clean["unchanged"], "field_change": diff["changed"][0],
            "order_findings": reasons, "duplicate": conflict["conflicts"][0]}


def transit(cli, work, archives, peer):
    manifest = json.loads((ROOT / "docs/benchmarks/transit-replay-manifest.json").read_text(encoding="utf-8"))
    paths = []
    for sample in manifest["samples"][1:3]:
        stamp = sample["sample_date"]
        source = archives / (stamp + ".zip")
        assert hashlib.sha256(source.read_bytes()).hexdigest() == sample["sha256"]
        out = work / (stamp + ".csv")
        with zipfile.ZipFile(source) as archive:
            out.write_bytes(archive.read("stops.txt"))
        paths.append(out)
    report = run(cli, "diff", *paths, "--key", "stop_id")
    assert report["old_rows"] == report["new_rows"] == 10211
    assert all(not report[x] for x in ("added", "removed", "columns_added", "columns_removed", "conflicts"))
    result = {row["key"][0]: {f["field"]: [f["before"], f["after"]] for f in row["fields"]}
              for row in report["changed"]}
    rows = [{r["stop_id"]: r for r in read_rows(path)} for path in paths]
    assert rows[0].keys() == rows[1].keys() and len(rows[0]) == 10211
    expected = {}
    for key, before in rows[0].items():
        after = rows[1][key]
        changes = {k: [v, after[k]] for k, v in before.items() if v != after[k]}
        if changes:
            expected[key] = changes
    assert result == expected and set(result) == {"9070101", "9170099", "9170100"}
    assert report["unchanged"] == 10208
    if peer:
        baseline = json.loads(subprocess.check_output([str(peer), *map(str, paths), "--key=stop_id", "--json"],
                                                      encoding="utf-8"))
        assert not any(baseline[k] for k in ("added", "removed", "columns_added", "columns_removed"))
        assert result == {row["key"]: row["changes"] for row in baseline["changed"]}
    return {"dates": [p.stem for p in paths], "rows_per_snapshot": report["old_rows"], "changed": result,
            "unchanged": report["unchanged"], "csv_diff_compared": bool(peer)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--peer", type=Path, help="csv-diff executable for the two pinned public archives")
    args = parser.parse_args()
    if args.peer and not args.archives:
        parser.error("--peer requires --archives")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        report = {"shop": replay(args.cli, work)}
        if args.archives:
            report["mbta"] = transit(args.cli, work, args.archives, args.peer)
        print(json.dumps(report, indent=2))
