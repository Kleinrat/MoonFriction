"""Check group counts and omission alerts against SQLite for bus timetables."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "examples/transit-replay"


def compare(cli, old, new, *options, status, group="trip_id"):
    result = subprocess.run(["node", str(cli), "csv", "counts", str(old), str(new),
                             "--group", group, *options], capture_output=True, encoding="utf-8")
    assert result.returncode == status, (result.returncode, status, result.stderr[:1200])
    response = json.loads(result.stderr if status == 2 else result.stdout)
    assert response["complete"] == (status != 2)
    assert response["ok"] == (status == 0)
    if status == 2:
        assert "report" not in response
        return response
    return response["report"]


def group_counts(db, table, source, group):
    db.execute(f"CREATE TABLE {table}(trip TEXT PRIMARY KEY, n INTEGER NOT NULL)")
    # Keep SQLite as an independent reader-side counting oracle; batch writes shorten transactions.
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        index = next(reader).index(group)
        db.executemany(f"INSERT INTO {table} VALUES (?,1) ON CONFLICT(trip) DO UPDATE SET n=n+1",
                       ((row[index],) for row in reader))
    return db.execute(f"SELECT sum(n), count(*) FROM {table}").fetchone()


def oracle_check(cli, old, new, min_drop=1, percent=0, group="trip_id"):
    with sqlite3.connect(":memory:") as db:
        old_stats = group_counts(db, "previous", old, group)
        new_stats = group_counts(db, "current", new, group)
        expected = db.execute("""
            WITH keys AS (SELECT trip FROM previous UNION SELECT trip FROM current),
            counts AS (SELECT keys.trip, coalesce(previous.n,0) AS p, coalesce(current.n,0) AS c
                       FROM keys LEFT JOIN previous USING(trip) LEFT JOIN current USING(trip))
            SELECT trip, p, c, c-p,
                   CASE WHEN p=0 THEN 'added' WHEN c=0 THEN 'disappeared'
                        WHEN c>p THEN 'increased' ELSE 'decreased' END,
                   p-c >= ? AND 100*(p-c) >= ?*p
            FROM counts WHERE c<>p ORDER BY trip
        """, (min_drop, percent)).fetchall()
    flagged = sum(row[-1] for row in expected)
    out = compare(cli, old, new, "--min-drop", str(min_drop), "--min-drop-percent", str(percent),
                  status=int(flagged > 0), group=group)
    assert (out["old_rows"], out["old_groups"]) == (old_stats[0] or 0, old_stats[1])
    assert (out["new_rows"], out["new_groups"]) == (new_stats[0] or 0, new_stats[1])
    assert (out["group_by"], out["min_loss"], out["min_percent"]) == ([group], min_drop, percent)
    assert out["alert_count"] == flagged
    actual = [(v["key"][0], v["old_count"], v["new_count"], v["delta"], v["kind"], v["alert"])
              for v in out["changes"]]
    assert actual == expected, (actual[:5], expected[:5])
    assert out["unchanged_groups"] == old_stats[1] - sum(row[1] > 0 for row in expected)
    return out


def offline(cli, work):
    original = SAMPLES / "week-1/stop_times.txt"
    missing = SAMPLES / "missing-stop/stop_times.txt"
    with original.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    with missing.open(encoding="utf-8", newline="") as f:
        subset = list(csv.DictReader(f))
    assert subset == [row for row in rows if row["stop_sequence"] != "2"] and len(subset) == 2

    # Exercise the actual relational validator as well. The edited file still references valid stops.
    catalog = SAMPLES / "week-1/stops.txt"
    with catalog.open(encoding="utf-8", newline="") as f:
        stop_fields = next(csv.reader(f))
    for data in (original, missing):
        shutil.copyfile(data, work / "times.csv")
        shutil.copyfile(catalog, work / "stops.csv")
        schema = lambda columns: {"fields": [{"name": col, "type": "string"} for col in columns]}
        descriptor = {"resources": [
            {"name": "stops", "path": "stops.csv", "schema": {**schema(stop_fields), "primaryKey": "stop_id"}},
            {"name": "times", "path": "times.csv", "schema": {**schema(rows[0]), "foreignKeys": [
                {"fields": "stop_id", "reference": {"resource": "stops", "fields": "stop_id"}}]}}]}
        file = work / "datapackage.json"
        file.write_text(json.dumps(descriptor), encoding="utf-8")
        check = subprocess.run(["node", str(cli), "validate", str(file)], capture_output=True, encoding="utf-8")
        assert check.returncode == 0 and json.loads(check.stdout)["ok"], (check.stdout, check.stderr)
    omitted = oracle_check(cli, original, missing)
    assert omitted["changes"] == [{"key": ["T1"], "kind": "decreased", "old_count": 3,
                                   "new_count": 2, "delta": -1, "alert": True}]

    variant = work / "timetable.csv"
    def write(fields, data):
        with variant.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(data)
    write(list(reversed(rows[0])), reversed(rows))
    assert oracle_check(cli, original, variant)["changes"] == []
    write(rows[0], [])
    assert oracle_check(cli, original, variant)["changes"][0]["kind"] == "disappeared"
    write(rows[0], [*subset, {**rows[1], "trip_id": "T2"}])
    balanced = oracle_check(cli, original, variant)
    assert balanced["old_rows"] == balanced["new_rows"] == 3 and balanced["alert_count"] == 1
    assert oracle_check(cli, original, missing, min_drop=2)["alert_count"] == 0
    assert oracle_check(cli, original, missing, percent=33)["alert_count"] == 1
    assert oracle_check(cli, original, missing, percent=34)["alert_count"] == 0
    write(rows[0], [*subset, {**rows[1], "trip_id": ""}])
    compare(cli, original, variant, status=2)
    return {"bus_trip": omitted["changes"][0], "missing_stop_references_before": 0,
            "missing_stop_references_after": 0, "unchanged_total_control": balanced["changes"]}


def public_feeds(cli, work, archives):
    manifest = json.loads((ROOT / "docs/benchmarks/transit-replay-manifest.json").read_text(encoding="utf-8"))
    samples = [s for s in manifest["samples"] if s["sample_date"] in ("20250110", "20250117")]
    assert [s["sample_date"] for s in samples] == ["20250110", "20250117"]
    paths = []
    for s in samples:
        date = s["sample_date"]
        source = archives / (date + ".zip")
        assert hashlib.sha256(source.read_bytes()).hexdigest() == s["sha256"]
        table = work / (date + ".csv")
        with zipfile.ZipFile(source) as z, z.open("stop_times.txt") as inp, table.open("wb") as out:
            shutil.copyfileobj(inp, out)
        paths.append(table)
    report = oracle_check(cli, *paths, min_drop=2, percent=20)
    digest = hashlib.sha256(json.dumps(report["changes"], ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"dates": [s["sample_date"] for s in samples], "min_drop": 2, "min_drop_percent": 20,
            **{k: report[k] for k in ("old_rows", "new_rows", "old_groups", "new_groups",
                                      "unchanged_groups", "alert_count")},
            "changed_groups": len(report["changes"]), "changes_sha256": digest,
            "samples": [row for row in report["changes"] if row["alert"]][:3]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    parser.add_argument("--archives", type=Path, help="directory containing the two pinned MBTA zip files")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as path:
        work = Path(path)
        result = {"fixture": offline(args.cli, work)}
        if args.archives:
            result["published_feeds"] = public_feeds(args.cli, work, args.archives)
        print(json.dumps(result, ensure_ascii=False, indent=2))
