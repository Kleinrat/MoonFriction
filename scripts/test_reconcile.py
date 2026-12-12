"""Compare the released CLI with independent CSV parsing and SQLite joins."""
import csv
import json
import io
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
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
    if "--native" in sys.argv:
        native = ROOT / "_build/native/release/build/examples/native-lookup/native-lookup.exe"
        other = subprocess.run([str(native), *run.args[2:]], capture_output=True, encoding="utf-8")
        assert other.returncode == run.returncode, other.stderr
        assert json.loads(other.stdout) == result
    return report


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        csv.writer(stream).writerows(rows)


def full_csv(master, detail):
    # Includes a quoted newline, literal quotes, leading zeros and a formula-shaped identifier.
    write(master, [["id"], ["001"], [" unused "], ["001 "], ["tail"]])
    refs = [' missing,"value"\nline ', '=1+1', *(f"00{i}" for i in range(4,12))]
    write(detail, [["ref"], [" 001 "], [" tail"], [" \t "], *[[r] for r in refs]])
    base = ["node", str(CLI), "reconcile", str(master), str(detail), "--key","id","ref"]
    for trim in (False, True):
        options = ["--trim-keys"] if trim else []
        result = subprocess.run(base + options + ["--format","csv","--max-examples","0"], capture_output=True)
        assert result.returncode == 1 and result.stdout.startswith(b"\xef\xbb\xbf")
        text = result.stdout.decode("utf-8-sig")
        assert text.endswith("\r\n")
        reader = csv.DictReader(io.StringIO(text, newline=""))
        exported = list(reader)
        assert len(reader.fieldnames) == 7
        expected = subprocess.run(base + options + ["--max-examples","100"],capture_output=True,encoding="utf8")
        report = json.loads(expected.stdout)["report"]
        assert report["matched"] == (1 if trim else 0)
        assert len(exported) == sum(g["count"] for g in report.values() if isinstance(g,dict))
        missing = [r for r in exported if r["问题分类"] == "明细找不到编号"]
        assert [json.loads(r["原始编号（JSON数组）"])[0] for r in missing][-len(refs):] == refs
        assert missing[-len(refs)]["起始行"] == "5" and missing[-len(refs)]["结束行"] == "6"
        if trim:
            conflict = next(r for r in exported if r["问题分类"] == "明细对应多条台账记录")
            assert conflict["原始编号（JSON数组）"] == '[" 001 "]' and conflict["关联台账行号"] == "第 2、4 行"
            assert all(r["匹配方式"] == "忽略首尾空白" for r in exported)
    write(master, [["id"], ["001"]])
    write(detail, [["ref"], ["001"]])
    clean = subprocess.run(base + ["--format","csv"], capture_output=True)
    assert clean.returncode == 0 and len(list(csv.reader(io.StringIO(clean.stdout.decode("utf-8-sig"))))) == 1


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
        full_csv(m, d)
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
