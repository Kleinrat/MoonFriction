"""Compare the released CLI with independent CSV parsing and SQLite joins."""
import csv
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/cli.mjs"


def records(file, columns):
    with file.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader)
        positions = [header.index(name) for name in columns]
        end = reader.line_num
        for row in reader:
            start, end = end + 1, reader.line_num
            key = [row[i] for i in positions]
            # The JSON-encoded tuple gives SQLite an unambiguous binary text key.
            yield json.dumps(key, ensure_ascii=False), int("" in key), start, end


def check(master, master_keys, detail, detail_keys, limit=5):
    groups = {}
    with sqlite3.connect(":memory:") as db:
        for table, file, columns in [("m", master, master_keys), ("d", detail, detail_keys)]:
            db.execute(f"CREATE TABLE {table}(k TEXT COLLATE BINARY, blank INTEGER, lo INTEGER, hi INTEGER)")
            db.executemany(f"INSERT INTO {table} VALUES(?,?,?,?)", records(file, columns))
        db.execute("CREATE VIEW sizes AS SELECT k, COUNT(*) AS n, MIN(lo) AS first FROM m WHERE NOT blank GROUP BY k")
        detail_join = "FROM d LEFT JOIN sizes ON d.k=sizes.k "
        queries = {
            "missing_reference": "SELECT d.k,lo,hi " + detail_join + "WHERE NOT blank AND n IS NULL ORDER BY lo",
            "ambiguous_reference": "SELECT d.k,lo,hi " + detail_join + "WHERE n>1 ORDER BY lo",
            "empty_reference": "SELECT k,lo,hi FROM d WHERE blank ORDER BY lo",
            "duplicate_master": "SELECT m.k,lo,hi FROM m JOIN sizes ON m.k=sizes.k WHERE lo>first ORDER BY lo",
            "empty_master": "SELECT k,lo,hi FROM m WHERE blank ORDER BY lo",
            "unused_master_keys": "SELECT m.k,lo,hi FROM m JOIN sizes ON m.k=sizes.k WHERE lo=first "
                                  "AND NOT EXISTS(SELECT 1 FROM d WHERE d.k=m.k) ORDER BY lo",
        }
        for group, query in queries.items():
            rows = list(db.execute(query))
            examples = []
            for key, lo, hi in rows[:limit]:
                witnesses = {"ambiguous_reference": 2, "duplicate_master": 1}.get(group, 0)
                matches = db.execute("SELECT lo,hi FROM m WHERE k=? ORDER BY lo LIMIT ?", (key, witnesses))
                examples.append(dict(key=json.loads(key), lines=[lo,hi], master_lines=[list(r) for r in matches]))
            groups[group] = dict(count=len(rows), examples=examples)
        report = dict(master_rows=db.execute("SELECT COUNT(*) FROM m").fetchone()[0],
                      detail_rows=db.execute("SELECT COUNT(*) FROM d").fetchone()[0],
                      matched=db.execute("SELECT COUNT(*) " + detail_join + "WHERE n=1").fetchone()[0], **groups)
    flags = [arg for m, d in zip(master_keys, detail_keys) for arg in ["--key", m, d]]
    run = subprocess.run(["node", str(CLI), "reconcile", str(master), str(detail), *flags, "--max-examples", str(limit)],
                         capture_output=True, encoding="utf-8")
    ok = (report["matched"] == report["detail_rows"] and
          not any(groups[k]["count"] for k in ["empty_master", "duplicate_master"]))
    assert run.returncode == (0 if ok else 1), run.stderr
    result = json.loads(run.stdout)
    assert result == dict(ok=ok, complete=True, report=report), (report, result)
    return report


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        csv.writer(stream).writerows(rows)


if __name__ == "__main__":
    public = ROOT / "examples/iana-tzdb"
    report = check(public/"countries.csv", ["country"], public/"memberships.csv", ["country"])
    assert (report["master_rows"], report["detail_rows"], report["matched"]) == (249, 423, 423)
    assert [r["key"] for r in report["unused_master_keys"]["examples"]] == [["BV"], ["HM"]]
    print("IANA 2025b: all 423 assignments matched; BV and HM were unreferenced in this file.")
    example = ROOT / "examples/equipment-audit"
    for prefix, expected in [("", 1), ("corrected-", 4)]:
        replay = check(example/(prefix+"master.csv"), ["设备编号"], example/(prefix+"loans.csv"), ["设备号"])
        assert replay["matched"] == expected
    with tempfile.TemporaryDirectory() as directory:
        m, d = [Path(directory)/f for f in ["主表.csv", "明细.csv"]]
        rng = random.Random(421)
        tokens = ["", "01", "1", " A", "a", "A", "x|y", '带"引号', "x,y", "a\nb", "甲"]
        def make(n):
            return [[rng.choice(tokens), rng.choice(tokens)] for _ in range(n)]
        write(m, [["a","b"], *make(75)])
        write(d, [["x","y"], *make(135)])
        for limit in [0, 1, 1000]:
            check(m, ["a","b"], d, ["y","x"], limit)
        write(d, [["y"]])
        with d.open("a") as stream:
            stream.write('bad,"unfinished')
        bad = subprocess.run(["node",str(CLI),"reconcile",str(m),str(d),"--key","a","y"], capture_output=True, text=True)
        assert bad.returncode == 2 and not json.loads(bad.stdout)["complete"]
    print("Seeded two-column tables: all six categories and source lines matched SQLite and Python CSV.")
