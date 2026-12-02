"""Replay the stop_times.stop_id -> stops.stop_id contract across ordered GTFS releases."""
import argparse
import csv
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path

from benchmark_external import run_cli_measured

ROOT = Path(__file__).resolve().parents[1]
TABLES = ("stops", "stop_times")


def digest(path):
    with path.open("rb") as stream:
        hasher = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def stage_input(path, work):
    names = [table + ".txt" for table in TABLES]
    if path.is_dir():
        for name in names:
            shutil.copyfile(path / name, work / name)
        return None
    with zipfile.ZipFile(path) as archive:
        for name in names:
            if archive.namelist().count(name) != 1:
                raise ValueError(f"{path}: expected one root {name}")
            with archive.open(name) as source, (work / name).open("wb") as dest:
                shutil.copyfileobj(source, dest)
    return digest(path)


def fields(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream, strict=True), [])
    if "stop_id" not in header or len(set(header)) != len(header) or "" in header:
        raise ValueError(f"{path}: expected unique named fields including stop_id")
    return header


def descriptor(work, headers, probe=False):
    resources = []
    for name in TABLES:
        schema = {"fields": [{"name": col, "type": "string"} for col in headers[name]]}
        filename = name + ".txt"
        if name == "stop_times":
            schema["foreignKeys"] = [{"fields": "stop_id", "reference": {"resource": "stops", "fields": "stop_id"}}]
            if probe:
                filename = "probe.txt"
        resources.append({"name": name, "path": filename, "format": "csv", "schema": schema})
    dest = work / ("probe.json" if probe else "datapackage.json")
    dest.write_text(json.dumps({"resources": resources}), encoding="utf-8")
    return dest


def records(path, header):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        next(reader)
        row_no = 0
        while True:
            start = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if len(row) != len(header):
                raise ValueError(f"{path}:{start}: expected {len(header)} fields, got {len(row)}")
            row_no += 1
            yield row_no, start, reader.line_num, row


MISSING_STOPS = """SELECT row,start,end,stop_id FROM visits WHERE stop_id <> ''
                   AND NOT EXISTS (SELECT 1 FROM stops WHERE stops.id=visits.stop_id)
                   ORDER BY row"""


def sql_answer(work, headers, sql_path):
    stop_col = headers["stops"].index("stop_id")
    visit_col = headers["stop_times"].index("stop_id")
    with closing(sqlite3.connect(sql_path)) as db, db:
        db.execute("CREATE TABLE stops(id TEXT, attributes TEXT)")
        # Canonical named values keep a column reordering from counting as a changed station.
        def stations():
            for _, _, _, record in records(work / "stops.txt", headers["stops"]):
                attributes = json.dumps(dict(zip(headers["stops"], record)), sort_keys=True, ensure_ascii=False)
                yield record[stop_col], attributes
        db.executemany("INSERT INTO stops VALUES (?,?)", stations())
        db.execute("CREATE INDEX stop_key ON stops(id)")
        db.execute("CREATE TABLE visits(row INTEGER PRIMARY KEY, start INTEGER, end INTEGER, stop_id TEXT)")
        db.executemany("INSERT INTO visits VALUES (?,?,?,?)",
                       ((n, start, end, r[visit_col]) for n, start, end, r in
                        records(work / "stop_times.txt", headers["stop_times"])))
        stops = db.execute("SELECT count(*) FROM stops").fetchone()[0]
        visits = db.execute("SELECT count(*) FROM visits").fetchone()[0]
        attributes = {}
        for key, values in db.execute("SELECT id, attributes FROM stops WHERE id <> '' ORDER BY id, attributes"):
            attributes.setdefault(key, []).append(values)
        errors = db.execute(MISSING_STOPS).fetchall()
    return stops, visits, attributes, errors


def cli(*args, expected_status=0):
    command = [shutil.which("node"), str(ROOT / "scripts/cli.mjs"), "index", *map(str, args)]
    if not command[0]:
        raise RuntimeError("node is required")
    if hasattr(os, "wait4"):
        measured = run_cli_measured(command, 3600)
        elapsed, peak = measured["elapsed_ms"], round(measured["peak_rss_mib"], 2)
        status, stdout, stderr = (measured[k] for k in ("exit_code", "stdout", "stderr"))
    else:
        start = time.perf_counter()
        proc = subprocess.run(command, capture_output=True, text=True, timeout=3600)
        elapsed, peak = (time.perf_counter() - start) * 1000, None
        status, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    if status != expected_status:
        raise RuntimeError(f"{args[0]} exited {status}, expected {expected_status}: {stderr[:2000]} {stdout[:1000]}")
    return json.loads(stdout), {"command": args[0], "ms": round(elapsed, 2), "peak_rss_mib": peak}


def verify(package, index, path, row_count, expected):
    if len(expected) > 1_000_000:
        raise ValueError("Too many errors for exact index diagnostic comparison")
    report, measured = cli("validate", package, index, "--source", "stop_times", "--max-errors", len(expected),
                           expected_status=int(bool(expected)))
    if (not report["complete"] or report["ok"] != (not expected) or report["error_count"] != len(expected)
            or report["resources"] != [{"name": "stop_times", "rows": row_count}]):
        raise ValueError(f"Incomplete scan or wrong counts: {str(report)[:1000]}")
    actual = []
    for e in report["errors"]:
        source = e["source"]
        if (e["code"], e["field"], e["resource"], source["path"]) != ("foreign-key", "stop_id", "stop_times", path):
            raise ValueError(f"Unexpected diagnostic: {e}")
        actual.append((e["row"], source["startLine"], source["endLine"]))
    if sorted(actual) != [tuple(e[:3]) for e in expected]:
        raise ValueError(f"{index.name}: diagnostic locations differ from SQLite")
    measured["matched_errors"] = len(actual)
    return measured


def row_info(record):
    return dict(zip(("row", "start_line", "end_line", "stop_id"), record))


def run(paths, work):
    prior_stops = {}
    prior_header = None
    incremental = work / "carried.sqlite"
    rounds = []
    for i, path in enumerate(paths):
        period = path.name if path.is_dir() else path.stem
        print(f"[{i+1}/{len(paths)}] {period}", file=sys.stderr, flush=True)
        archive_hash = stage_input(path, work)
        headers = {name: fields(work / (name + ".txt")) for name in TABLES}
        package = descriptor(work, headers)
        sql_path = work / "oracle.sqlite"
        stops, visits, station_rows, expected = sql_answer(work, headers, sql_path)
        ids = station_rows.keys()
        retired = prior_stops.keys() - ids
        probe_id = min(retired) if retired else "__moonfriction_unknown_stop__"
        while probe_id in ids:
            probe_id += "_"
        probe_path = work / "probe.txt"
        header = headers["stop_times"]
        with (work / "stop_times.txt").open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            next(reader)
            row = next(reader, [""] * len(header))
        row[header.index("stop_id")] = probe_id
        with probe_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerows([header, row])
        with closing(sqlite3.connect(sql_path)) as db, db:
            db.execute("CREATE TEMP TABLE visits(row INTEGER, start INTEGER, end INTEGER, stop_id TEXT)")
            db.executemany("INSERT INTO temp.visits VALUES (?,?,?,?)",
                           ((n, start, end, r[header.index("stop_id")])
                            for n, start, end, r in records(probe_path, header)))
            probe_errors = db.execute(MISSING_STOPS).fetchall()
        sql_path.unlink()
        if len(probe_errors) != 1 or probe_errors[0][3] != probe_id:
            raise ValueError("Injected stop_id was not independently detected by SQLite")
        probe = descriptor(work, headers, probe=True)
        fresh = work / f"rebuild-{i}.sqlite"
        schema_change = prior_header is not None and prior_header != headers["stops"]
        if schema_change:
            incremental = work / f"carried-{i}.sqlite"
        output = {"period": period, "archive_sha256": archive_hash,
                  "table_sha256": {t: digest(work / (t + ".txt")) for t in TABLES},
                  "stop_rows": stops, "stop_times_rows": visits, "distinct_stop_ids": len(ids),
                  "added_stop_ids": len(ids - prior_stops.keys()), "removed_stop_ids": len(retired),
                  "modified_retained_stop_ids": sum(station_rows[k] != prior_stops[k] for k in ids & prior_stops.keys()),
                  "original": {"expected_errors": len(expected), "error_examples": [row_info(e) for e in expected[:10]],
                               "error_sha256": hashlib.sha256(json.dumps(expected, separators=(",", ":")).encode()).hexdigest()},
                  "injected": {**row_info(probe_errors[0]), "path":"probe.txt", "retired_stop": bool(retired)}}
        order = ["rebuild", "incremental"] if i % 2 else ["incremental", "rebuild"]
        for variant in order:
            index = incremental if variant == "incremental" else fresh
            args = ("update", package, index) if index.exists() else ("build", package, index, "stops", "stop_id")
            report, measured = cli(*args)
            output[variant] = {**measured, "revision": report["revision"], "stats": report["stats"]}
            output["original"][variant] = verify(package, index, "stop_times.txt", visits, expected)
            output["injected"][variant] = verify(probe, index, "probe.txt", 1, probe_errors)
        output["target_schema_changed"] = schema_change
        rounds.append(output)
        prior_stops, prior_header = station_rows, headers["stops"]
        fresh.unlink()
    return {"contract": "stop_times.stop_id references stops.stop_id (nonempty text keys)",
            "environment": {"platform": platform.platform(), "machine": platform.machine(),
                            "node": subprocess.check_output(["node", "--version"], text=True).strip(),
                            "sqlite": sqlite3.sqlite_version, "python": platform.python_version()},
            "measurement": "Per Node process including startup; alternating build order; RSS from wait4 on POSIX, null otherwise. "
                           "Full original files and a separate one-row probe are checked with each index. "
                           "ZIP extraction, independent SQL, and hashing are outside Node timings.",
            "rounds": rounds}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("periods", nargs="+", type=Path, help="directories or fixed GTFS zips, in chronological order")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="moonfriction-transit-") as tmp:
        print(json.dumps(run(args.periods, Path(tmp)), indent=2))
