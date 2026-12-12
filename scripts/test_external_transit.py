"""Validate trips/stops/stop_times from a pinned MBTA archive; no feed data is redistributed."""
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
ARCHIVE_SHA = "ae8cde850b457c869f70cee271186e8efb41be4579891b3dda1e2f543b2cfdf3"
TABLES = {"stops": "stop_id", "trips": "trip_id", "stop_times": None}


def probe(directory, measure=None):
    resources = []
    with sqlite3.connect(directory / "oracle.db") as db:
        for table, primary in TABLES.items():
            path = directory / (table + ".txt")
            with path.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                schema = {"fields": [{"name": name} for name in reader.fieldnames]}
                if primary:
                    schema["primaryKey"] = primary
                    db.execute(f"CREATE TABLE {table}(id TEXT PRIMARY KEY)")
                    db.executemany(f"INSERT INTO {table} VALUES (?)", ((r[primary],) for r in reader))
                else:
                    schema["foreignKeys"] = [
                        {"fields": key, "reference": {"resource": target, "fields": key}}
                        for target, key in TABLES.items() if key
                    ]
                    db.execute("CREATE TABLE visits(stop_id TEXT, trip_id TEXT, line INT)")
                    db.executemany("INSERT INTO visits VALUES (?,?,?)",
                                   ((r["stop_id"], r["trip_id"], reader.line_num) for r in reader))
                resources.append({"name": table, "path": path.name, "schema": schema, "format": "csv"})
        manifest = directory / "datapackage.json"
        manifest.write_text(json.dumps({"resources": resources}), encoding="utf-8")
        def compare():
            expected = set()
            for target, key in TABLES.items():
                if key:
                    query = (f"SELECT v.rowid, v.line FROM visits v WHERE v.{key} <> '' "
                             f"AND NOT EXISTS (SELECT 1 FROM {target} t WHERE t.id=v.{key})")
                    expected.update((row, line, key) for row, line in db.execute(query))
            if measure is None:
                result = subprocess.run(["node", str(ROOT / "scripts/cli.mjs"), "validate-external",
                                         str(manifest), "--memory-mib", "4", "--max-errors", str(len(expected)+1)],
                                        capture_output=True, text=True)
                if result.returncode != int(bool(expected)):
                    raise RuntimeError(result.stderr or result.stdout[:500])
                report = json.loads(result.stdout)
            else:
                report = measure(manifest, expected)
            assert report["complete"] and report["error_count"] == len(expected)
            assert all(e["resource"] == "stop_times" and e["source"]["path"] == "stop_times.txt"
                       and e["code"] == "foreign-key" for e in report["errors"])
            assert {(e["row"], e["source"]["endLine"], e["field"]) for e in report["errors"]} == expected
            return report
        original = compare()
        assert original["ok"]
        key = "__moonfriction_unknown_stop__"
        assert db.execute("SELECT COUNT(*) FROM stops WHERE id=?", (key,)).fetchone()[0] == 0
        with (directory / "stop_times.txt").open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            row = next(reader)
            header = reader.fieldnames
        row["stop_id"] = key
        with (directory / "stop_times.txt").open("a", encoding="utf-8", newline="") as stream:
            csv.DictWriter(stream, fieldnames=header, lineterminator="\n").writerow(row)
        last = db.execute("SELECT MAX(line) FROM visits").fetchone()[0] + 1
        db.execute("INSERT INTO visits VALUES (?,?,?)", (key, row["trip_id"], last))
        broken = compare()
        assert len(broken["errors"]) == 1 and broken["errors"][0]["source"]["startLine"] == last
        return {"resources": original["resources"], "injected": broken["errors"][0],
                "archive_sha256": ARCHIVE_SHA}


def replay_archive(archive, measure=None):
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != ARCHIVE_SHA:
        raise SystemExit("Expected MBTA 20250131.zip with SHA-256 " + ARCHIVE_SHA)
    with tempfile.TemporaryDirectory() as temp, zipfile.ZipFile(archive) as bundle:
        directory = Path(temp)
        for table in TABLES:
            name = table + ".txt"
            with bundle.open(name) as src, (directory / name).open("wb") as dst:
                shutil.copyfileobj(src, dst)
        return probe(directory, measure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    print(json.dumps(replay_archive(parser.parse_args().archive), indent=2))
