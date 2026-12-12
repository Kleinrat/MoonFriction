#!/usr/bin/env python3
"""Reproduce OpenFlights evidence with Python's CSV reader and independent SQLite joins."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
OLD = "b985a7dc0d7b0dd34ea5fa6dbfff7370023d4941"
NEW = "2431d4d4089c1ab5ae41e56e03d331347b3a65dc"
URL = "https://raw.githubusercontent.com/jpatokal/openflights/{}/data/{}"
ROUTES_SHA = "bd373706238134f619c624c606dccc74c05c2582a977c489c81de501735f2390"
SOURCES = [
    (OLD, "airports-extended.dat", "a2550d732536c08c817069b70fe8cee8488347c28bb7ff3dc58a8c01b23ece8d"),
    (NEW, "airports-extended.dat", "11d70dbfa6ecb99be0453c5b772a1983731a3bc44a07a1f0eee1a3e425767cd4"),
    (OLD, "routes.dat", ROUTES_SHA),
    (NEW, "routes.dat", ROUTES_SHA),
]
SLICE_SHA = {
    "before.csv": "2b243a562d317c8e0ca102a4d01161119f7e1a6cdda9a9cb0a404ce9087806bb",
    "after.csv": "cad2952d4470996c392ba7dedbdb711c7e6daf142790856556af61d1b2b97aba",
    "ends.csv": "2397f1cd4a71f3f93ff15713a967952e6a17a05377b1ff3d0e54816f89de9b71",
}
AIRPORT_COLS = ["id", "code", "icao", "name", "raw_line"]
END_COLS = ["raw_line", "side", "id", "code"]
SLICE_END_COLS = END_COLS + ["airline", "src", "dst"]
FULL_COUNTS = {
    "id": {},
    "code": {"restored": 163, "target_removed": 147, "already_missing": 42},
    "id+code": {"target_removed": 884, "already_missing": 231, "restored": 6},
}
SLICE_COUNTS = {"id": {}, "code": {}, "id+code": {"target_removed": 719}}


def require(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path, width, header=None):
    """Original data and exported fixtures have one physical line per record."""
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f, strict=True)
        start = 1
        if header is not None:
            require(next(reader), header, f"{path.name} header")
            start = 2
        for line, row in enumerate(reader, start):
            require(reader.line_num, line, f"{path.name} physical line")
            require(len(row), width, f"{path.name}:{line} field count")
            yield line, row


def write_rows(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def raw_input(source, temp, cache):
    revision, filename, digest = source
    name = f"{revision[:6]}-{filename}"
    cached = cache / name if cache else None
    if cached and cached.is_file():
        path = cached
    else:
        path = temp / name
        with urlopen(URL.format(revision, filename), timeout=60) as response:
            payload = response.read(16 * 1024 * 1024 + 1)
        if len(payload) > 16 * 1024 * 1024:
            raise ValueError("Upstream file exceeds 16 MiB")
        path.write_bytes(payload)
    require(sha(path), digest, name + " SHA-256")
    return path


def run_cli(cli, arguments):
    proc = subprocess.run(["node", str(cli), "csv", *map(str, arguments)],
                          capture_output=True, text=True, encoding="utf-8", timeout=180)
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"CLI exit {proc.returncode}: {proc.stderr[:1500]}")
    result = json.loads(proc.stdout)
    require(result["complete"], True, "complete report")
    require(result["ok"], proc.returncode == 0, "report status")
    return result["report"], proc.returncode


def import_csv(db, name, path, header):
    # Preserve file-relative physical positions (header is line 1).
    db.execute(f"CREATE TABLE {name} (lineno INTEGER PRIMARY KEY, "
               + ", ".join(f"{col} TEXT" for col in header) + ")")
    db.executemany(f"INSERT INTO {name} VALUES (" + ",".join("?" for _ in range(len(header)+1)) + ")",
                   ((n, *row) for n, row in read_rows(path, len(header), header)))


def endpoint_header(ends):
    return SLICE_END_COLS if ends.name == "ends.csv" else END_COLS


def verify_impact(cli, before, after, ends, keys):
    db = sqlite3.connect(":memory:")
    for table, path in [("b", before), ("a", after)]:
        import_csv(db, table, path, AIRPORT_COLS)
        db.execute(f"CREATE UNIQUE INDEX {table}_key ON {table} ({','.join(keys)})")
    import_csv(db, "e", ends, endpoint_header(ends))
    db.execute("CREATE UNIQUE INDEX e_key ON e (raw_line, side)")

    args = ["impact", before, after, ends, ends, "--child-key", "raw_line", "--child-key", "side"]
    for col in keys:
        args += ["--parent-key", col, "--ref", col]
    report, status = run_cli(cli, args)
    require(report["child_conflicts"], [], "child conflicts")
    require(report["parent_conflicts"], [], "parent conflicts")

    b_join = " AND ".join(f"e.{key}=b.{key}" for key in keys)
    a_join = " AND ".join(f"e.{key}=a.{key}" for key in keys)
    expected = {}
    for line, side, ident, code, n, o, p in db.execute(f"""
        SELECT e.raw_line,e.side,e.id,e.code,e.lineno,b.lineno,a.lineno
        FROM e LEFT JOIN b ON {b_join} LEFT JOIN a ON {a_join}
        WHERE b.lineno IS NULL OR a.lineno IS NULL
    """):
        ref = [{"id": ident, "code": code}[key] for key in keys]
        reason = "already_missing" if not o and not p else "target_removed" if not p else "restored"
        expected[line, side] = {
            "key": [line, side], "reason": reason, "old_reference": ref, "new_reference": ref,
            "old_child_lines": [n, n], "new_child_lines": [n, n],
            "old_parent_lines": [[o, o]] if o else [], "new_parent_lines": [[p, p]] if p else [],
            "old_status": "matched" if o else "missing", "new_status": "matched" if p else "missing",
        }

    require(status, int(any(i["new_status"] == "missing" for i in expected.values())), "impact exit code")
    require(len(report["findings"]), len(expected), "impact finding count")
    for item in report["findings"]:
        key = tuple(item["key"])
        require(item, expected.pop(key), f"impact child {key}")
    require(expected, {}, "unreported impact findings")
    db.close()
    return report["findings"]


def verify_drift(cli, before, after, ends, expected_totals):
    db = sqlite3.connect(":memory:")
    for table, path in [("b", before), ("a", after)]:
        import_csv(db, table, path, AIRPORT_COLS)
        db.execute(f"CREATE UNIQUE INDEX {table}_code ON {table} (code)")
    import_csv(db, "e", ends, endpoint_header(ends))

    # Classify using independent SQL joins; retain physical lines for every changed endpoint.
    db.execute("""CREATE TABLE joined AS
        SELECT e.lineno,e.raw_line,e.side,e.code,e.id AS expected,b.id AS previous,a.id AS current,
               CASE WHEN b.id IS NULL OR a.id IS NULL OR e.code='' THEN 'unresolved'
                    WHEN b.id=a.id THEN 'stable' ELSE 'changed_references' END AS state,
               CASE WHEN e.id='' THEN 'unknown' WHEN e.id=b.id THEN 'previous'
                    WHEN e.id=a.id THEN 'current' ELSE 'other' END AS kind
        FROM e LEFT JOIN b ON e.code=b.code LEFT JOIN a ON e.code=a.code
    """)
    totals = {"stable": 0, "unresolved": 0, "changed_references": 0}
    totals.update(dict(db.execute("SELECT state,count(*) FROM joined GROUP BY state")))
    require(totals, expected_totals, "reference classification totals")
    expected = dict(totals)
    for table, key in [("b","before_rows"), ("a","after_rows"), ("e","reference_rows")]:
        expected[key] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    expected["changes"] = []
    for code, old, new, old_line, new_line in db.execute("""
        SELECT b.code,b.id,a.id,b.lineno,a.lineno
        FROM b JOIN a USING(code) WHERE b.id<>a.id ORDER BY b.lineno
    """):
        rows = list(db.execute("""
            SELECT lineno,expected,kind FROM joined
            WHERE code=? AND state='changed_references' ORDER BY lineno
        """, (code,)))
        counts = Counter(kind for _, _, kind in rows)
        expected["changes"].append({
            "code": code, "before": old, "after": new,
            "before_lines": [old_line, old_line], "after_lines": [new_line, new_line],
            "references": len(rows), **{k: counts[k] for k in ("previous", "current", "other", "unknown")},
            "examples": [{"lines": [n,n], "expected": owner, "kind": kind} for n, owner, kind in rows],
        })

    cmd = ["code-drift", before, after, ends, "--code", "code", "--owner", "id", "--ref", "code", "--expected", "id"]
    # Compare all available example rows and also verify the default first-five samples.
    # Reporting cap is large enough for every changed endpoint in the pinned datasets.
    for limit in (5, 1000):
        report, status = run_cli(cli, cmd if limit == 5 else cmd + ["--max-examples", limit])
        require(status, int(totals["changed_references"] > 0), "code-drift exit code")
        limit_report = dict(expected)
        limit_report["changes"] = [dict(change, examples=change["examples"][:limit])
                                   for change in expected["changes"]]
        require(set(report), set(limit_report), "code-drift report fields")
        require({k: v for k, v in report.items() if k != "changes"},
                {k: v for k, v in limit_report.items() if k != "changes"}, "code-drift totals")
        require(len(report["changes"]), len(limit_report["changes"]), "changed mapping count")
        for actual, wanted in zip(report["changes"], limit_report["changes"]):
            require(set(actual), set(wanted), "changed mapping fields")
            require({k: v for k, v in actual.items() if k != "examples"},
                    {k: v for k, v in wanted.items() if k != "examples"}, f"change {wanted['code']}")
            require(len(actual["examples"]), len(wanted["examples"]), f"sample count {wanted['code']}")
            for a, b in zip(actual["examples"], wanted["examples"]):
                require(a, b, f"change sample {wanted['code']}")
    db.close()
    # Keep the audit output compact: the complete sets have already been compared.
    return {**expected, "changes": [dict(x, examples=x["examples"][:5]) for x in expected["changes"]]}


def raw_db(temp, cache):
    files = [raw_input(source, temp, cache) for source in SOURCES]
    require(files[2].read_bytes() == files[3].read_bytes(), True, "identical route files")
    db = sqlite3.connect(":memory:")
    for table, file in zip(("before", "after"), files[:2]):
        db.execute(f"""CREATE TABLE {table} (raw_line INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
                   code TEXT, icao TEXT, name TEXT)""")
        db.executemany(f"INSERT INTO {table} VALUES (?,?,?,?,?)",
                       ((n, row[0], None if row[4] in ("", r"\N") else row[4], row[5], row[1])
                        for n, row in read_rows(file, 14)))
        db.execute(f"CREATE UNIQUE INDEX {table}_code ON {table} (code)")
    db.execute("""CREATE TABLE routes (raw_line INTEGER PRIMARY KEY, airline TEXT,
              src TEXT, src_id TEXT, dst TEXT, dst_id TEXT)""")
    db.executemany("INSERT INTO routes VALUES (?,?,?,?,?,?)",
                   ((n, row[0], row[2], row[3], row[4], row[5]) for n, row in read_rows(files[2], 9)))
    db.execute("""CREATE TABLE endpoints AS
        SELECT raw_line, 'src' AS side, src_id AS id, src AS code FROM routes
        UNION ALL
        SELECT raw_line, 'dst', dst_id, dst FROM routes
        ORDER BY raw_line, side DESC""")
    db.execute("UPDATE endpoints SET id=NULL WHERE id IN ('',?)", (r"\N",))
    db.execute("CREATE UNIQUE INDEX endpoints_key ON endpoints (raw_line,side)")
    require(db.execute("SELECT count(*) FROM endpoints WHERE length(code)<>3").fetchone()[0], 0,
            "every route endpoint has a three-character code")
    require(db.execute("SELECT count(*) FROM routes").fetchone()[0], 67663, "route count")
    require(db.execute("SELECT count(*) FROM endpoints").fetchone()[0], 135326, "endpoint count")
    require(db.execute("SELECT count(*) FROM endpoints WHERE id IS NULL").fetchone()[0], 441, "missing ID")
    for table, expected in [("before", (12304, 6889)), ("after", (12667, 6924))]:
        require(db.execute(f"SELECT count(*),count(code) FROM {table}").fetchone(), expected,
                table + " airport counts")
    return db


def verify_full(cli, temp, cache):
    db = raw_db(temp, cache)
    # Find all codes with a changed ID; do not preselect a known code.
    changes = list(db.execute("""
        SELECT b.code,b.id,a.id,count(e.side),count(DISTINCT e.raw_line),
               SUM(CASE WHEN b.id=e.id THEN 1 ELSE 0 END)
        FROM before b JOIN after a USING (code)
        LEFT JOIN endpoints e ON e.code=b.code
        WHERE b.id<>a.id GROUP BY b.code ORDER BY count(e.side) DESC,b.code
    """))
    require(changes, [("IST", "1701", "13696", 719, 719, 719),
                      ("JGS", "6428", "6964", 18, 18, 18),
                      ("ISL", "13696", "1701", 0, 0, 0)], "all changed code mappings")
    for table in ("before", "after"):
        for suffix, condition in [("-ids", "1"), ("", "code IS NOT NULL")]:
            write_rows(temp / f"{table}{suffix}.csv", AIRPORT_COLS,
                       db.execute(f"SELECT id,code,icao,name,raw_line FROM {table} WHERE {condition} ORDER BY raw_line"))
    ends = temp / "ends-full.csv"
    write_rows(ends, END_COLS, db.execute(
        "SELECT raw_line,side,id,code FROM endpoints WHERE id IS NOT NULL ORDER BY raw_line,side DESC"))

    full = {}
    example = None
    for keys in (["id"], ["code"], ["id", "code"]):
        suffix = "-ids" if keys == ["id"] else ""
        findings = verify_impact(cli, temp / f"before{suffix}.csv", temp / f"after{suffix}.csv", ends, keys)
        name = "+".join(keys)
        full[name] = dict(Counter(item["reason"] for item in findings))
        if keys == ["id", "code"]:
            require(dict(Counter(tuple(i["new_reference"]) for i in findings if i["reason"] == "target_removed")),
                    {("1701", "IST"): 719, ("4085", "INC"): 131, ("6428", "JGS"): 18, ("5712", "GSM"): 16},
                    "lost ID+code combinations")
            example = next(i for i in findings if i["key"] == ["2828", "dst"])
    require(full, FULL_COUNTS, "all full impact counts")

    # Rebuild the published slice around the changed code with most historical endpoints.
    focus, old_id, new_id, *_ = changes[0]
    slice_dir = temp / "slice"
    slice_dir.mkdir()
    for table in ("before", "after"):
        write_rows(slice_dir / f"{table}.csv", AIRPORT_COLS, db.execute(
            f"SELECT id,code,icao,name,raw_line FROM {table} WHERE id IN (?,?) ORDER BY raw_line",
            (old_id, new_id)))
    focus_codes = [row[0] for row in db.execute(
        "SELECT code FROM before WHERE id IN (?,?) UNION SELECT code FROM after WHERE id IN (?,?)",
        (old_id, new_id, old_id, new_id))]
    placeholders = ",".join("?" for _ in focus_codes)
    write_rows(slice_dir / "ends.csv", SLICE_END_COLS, db.execute(f"""
        SELECT e.raw_line,side,id,code,airline,src,dst
        FROM endpoints e JOIN routes r USING(raw_line) WHERE code IN ({placeholders})
        ORDER BY e.raw_line,e.side DESC
    """, focus_codes))
    require({p.name: sha(p) for p in slice_dir.glob("*.csv")}, SLICE_SHA, "rebuilt slice hashes")
    # Unlike impact, code-drift accepts absent expected IDs and checks all endpoints.
    all_ends = temp / "drift-full.csv"
    write_rows(all_ends, END_COLS, db.execute(
        "SELECT raw_line,side,id,code FROM endpoints ORDER BY raw_line,side DESC"))
    drift = verify_drift(cli, temp / "before.csv", temp / "after.csv", all_ends,
                         {"stable": 134121, "unresolved": 468, "changed_references": 737})
    db.close()
    return {
        "routes": 67663, "endpoints": 135326, "impact_excluded_missing_id": 441,
        "impact": full, "code_drift": drift, "changed_codes": changes, "focus": focus,
        "impact_example": example, "rebuilt_slice_sha256": SLICE_SHA,
    }


def verify_slice(cli):
    files = (HERE / "before.csv", HERE / "after.csv", HERE / "ends.csv")
    require({p.name: sha(p) for p in files}, SLICE_SHA, "checked-in slice hashes")
    totals = {}
    for keys in (["id"], ["code"], ["id", "code"]):
        findings = verify_impact(cli, *files, keys)
        totals["+".join(keys)] = dict(Counter(i["reason"] for i in findings))
    require(totals, SLICE_COUNTS, "slice impact counts")

    db = sqlite3.connect(":memory:")
    import_csv(db, "e", files[2], SLICE_END_COLS)
    summary = db.execute("SELECT count(*),count(DISTINCT raw_line),count(DISTINCT airline) FROM e").fetchone()
    require(summary, (719, 719, 70), "slice unique route lines and airline codes")
    sides = dict(db.execute("SELECT side,count(*) FROM e GROUP BY side"))
    require(sides, {"src": 358, "dst": 361}, "slice endpoint direction")
    sample = db.execute("SELECT raw_line,side,id,code,airline,src,dst,lineno FROM e WHERE raw_line='2828'").fetchone()
    require(sample, ("2828", "dst", "1701", "IST", "7J", "DYU", "IST", 2), "sample route endpoint")
    db.close()
    drift = verify_drift(cli, *files, {"stable": 0, "unresolved": 0, "changed_references": 719})
    return {"impact": totals, "code_drift": drift, "endpoints": summary[0], "distinct_routes": summary[1],
            "distinct_airlines": summary[2], "sides": sides, "sample": sample}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="also download and verify pinned upstream data")
    parser.add_argument("--cache", type=Path, help="read existing pinned files from this directory if available")
    parser.add_argument("--cli", type=Path, default=HERE.parent.parent / "scripts" / "cli.mjs",
                        help="path to a built MoonFriction CLI")
    args = parser.parse_args()
    result = verify_slice(args.cli.resolve())
    out = {"slice": result}
    if args.full:
        with tempfile.TemporaryDirectory(prefix="moonfriction-openflights-") as tmp:
            full = verify_full(args.cli.resolve(), Path(tmp), args.cache)
            out["full"] = full
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
