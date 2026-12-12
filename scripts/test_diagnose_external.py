"""External CSV diagnosis regression checks (Python 3.9+ standard library only).

SQL independently computes tuple-key multiplicities, joins and balances from
the CSV bytes. No in-memory MoonFriction diagnosis, JS helpers or downloads.
Run from a checkout or pass --cli to the entry point of an offline pack.
"""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import os

ROOT = Path(__file__).resolve().parents[1]
CHANGE_TYPES = ("missing", "added", "moved", "conflict")
ATTRIBUTIONS = ("missing", "added", "moved_in", "moved_out", "conflict_old", "conflict_new")
SUMMARY_FIELDS = ("missing", "added", "moved", "conflicts", "alerts")


def packed(values):
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))


def read_records(file, keys, groups):
    with file.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.reader(src, strict=True)
        header = next(reader)
        assert len(header) == len(set(header)), header
        key_columns = [header.index(k) for k in keys]
        group_columns = [header.index(g) for g in groups]
        previous = reader.line_num
        for row in reader:
            # csv.reader accounts for physical lines, including quoted CRLF.
            # We cannot use the logical record index as a provenance span.
            assert len(row) == len(header), row
            key = [row[i] for i in key_columns]
            group = [row[i] for i in group_columns]
            yield packed(key), packed(group), all(key), previous + 1, reader.line_num
            previous = reader.line_num


def load(db, side, file, keys, groups, unique=False):
    # Benchmark keys are unique by construction, verified by SQLite's PK.
    # The regression fixtures use the unrestricted multiplicity-preserving form.
    db.execute(f"""CREATE TABLE {side}(
        k TEXT NOT NULL { "PRIMARY KEY" if unique else "" },
        g TEXT NOT NULL, valid INTEGER NOT NULL, lo INTEGER NOT NULL, hi INTEGER NOT NULL)
        { "WITHOUT ROWID" if unique else "" }""")
    # A separate CSV reader supplies the data. This is not a side channel from
    # the fixture generator. The executable can only see the CSV files.
    batch = []
    total = 0
    for record in read_records(file, keys, groups):
        batch.append(record)
        total += 1
        if len(batch) == 8192:
            db.executemany(f"INSERT INTO {side} VALUES (?,?,?,?,?)", batch)
            batch.clear()
    db.executemany(f"INSERT INTO {side} VALUES (?,?,?,?,?)", batch)
    if not unique:
        db.execute(f"CREATE INDEX {side}_keys ON {side}(k)")
    db.commit()
    return total


def oracle(files, keys, groups, loss=1, percent=0, db_file=":memory:", unique=False):
    """Return expected events, group balances and summary, independent of CLI."""
    db = sqlite3.connect(db_file)
    try:
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        db.execute("PRAGMA temp_store=FILE")
        old_rows = load(db, "old", files[0], keys, groups, unique)
        new_rows = load(db, "new", files[1], keys, groups, unique)

        if unique:
            # A PK ensures this optimized join is equivalent to multiplicity
            # alignment only for the benchmark's unique, nonempty tuples.
            for side in ("old", "new"):
                assert db.execute(f"SELECT count(*) FROM {side} WHERE NOT valid").fetchone()[0] == 0
            db.execute("CREATE VIEW pairs AS SELECT o.k,o.g AS go,n.g AS gn,o.lo AS ol,o.hi AS oh,n.lo AS nl,n.hi AS nh FROM old o LEFT JOIN new n USING(k) UNION ALL SELECT n.k,NULL,n.g,NULL,NULL,n.lo,n.hi FROM new n LEFT JOIN old o USING(k) WHERE o.k IS NULL")
            conflicts = []
        else:
            for side in ("old", "new"):
                db.execute(f"CREATE TABLE {side}_identity AS SELECT k,valid,count(*) AS n FROM {side} GROUP BY k,valid")
                db.execute(f"CREATE UNIQUE INDEX {side}_identity_keys ON {side}_identity(k)")
            db.execute("""CREATE TABLE identity AS
                SELECT keys.k,coalesce(a.valid,b.valid) AS valid,coalesce(a.n,0) AS a,coalesce(b.n,0) AS b
                FROM (SELECT k FROM old_identity UNION SELECT k FROM new_identity) keys
                LEFT JOIN old_identity a USING(k) LEFT JOIN new_identity b USING(k)""")
            db.execute("CREATE UNIQUE INDEX identity_keys ON identity(k)")
            db.execute("""CREATE VIEW pairs AS
                SELECT i.k,o.g AS go,n.g AS gn,o.lo AS ol,o.hi AS oh,n.lo AS nl,n.hi AS nh
                FROM identity i LEFT JOIN old o USING(k) LEFT JOIN new n USING(k)
                WHERE i.valid AND i.a<=1 AND i.b<=1""")
            conflicts = [dict(type="conflict", key=json.loads(k), reason="duplicate_key" if valid else "empty_key",
                              old_count=a, new_count=b)
                         for k, valid, a, b in db.execute("SELECT * FROM identity WHERE NOT valid OR a>1 OR b>1")]

        db.execute("""CREATE TABLE counts AS
            WITH a AS (SELECT g,count(*) AS n FROM old GROUP BY g),
                 b AS (SELECT g,count(*) AS n FROM new GROUP BY g),
                 all_groups AS (SELECT g FROM a UNION SELECT g FROM b)
            SELECT all_groups.g,coalesce(a.n,0) AS a,coalesce(b.n,0) AS b
            FROM all_groups LEFT JOIN a USING(g) LEFT JOIN b USING(g)""")
        db.execute("CREATE UNIQUE INDEX count_groups ON counts(g)")

        # Materialize changes only, not every matched identity, so the large
        # benchmark avoids retaining its unchanged records in Python or SQLite.
        db.execute("CREATE TABLE changes AS SELECT * FROM pairs WHERE go IS NULL OR gn IS NULL OR go<>gn")
        events = list(conflicts)
        events.extend(
            dict(type="missing", key=json.loads(k), group=json.loads(g), old_lines=[lo, hi],
                 reason="group_disappeared" if b == 0 else "group_decreased" if b < a else "count_offset")
            for k, g, lo, hi, a, b in db.execute(
                "SELECT k,go,ol,oh,a,b FROM changes JOIN counts ON counts.g=go WHERE gn IS NULL"))
        events.extend(dict(type="added", key=json.loads(k), group=json.loads(g), new_lines=[lo, hi])
                      for k, g, lo, hi in db.execute("SELECT k,gn,nl,nh FROM changes WHERE go IS NULL"))
        events.extend(dict(type="moved", key=json.loads(k), old_group=json.loads(go), new_group=json.loads(gn),
                           old_lines=[ol, oh], new_lines=[nl, nh])
                      for k, go, gn, ol, oh, nl, nh in db.execute(
                          "SELECT k,go,gn,ol,oh,nl,nh FROM changes WHERE go<>gn"))
        db.execute("""CREATE TABLE attributions(g TEXT, kind TEXT)
        """)
        for group, kind, condition in (
            ("go", "missing", "gn IS NULL"),
            ("gn", "added", "go IS NULL"),
            ("go", "moved_out", "go<>gn"),
            ("gn", "moved_in", "go<>gn"),
        ):
            db.execute(f"INSERT INTO attributions SELECT {group},'{kind}' FROM changes WHERE {condition}")
        if not unique:
            for side in ("old", "new"):
                db.execute(f"""INSERT INTO attributions SELECT r.g,'conflict_{side}'
                    FROM {side} r JOIN identity i USING(k) WHERE NOT i.valid OR i.a>1 OR i.b>1""")
        db.execute("CREATE INDEX attribution_groups ON attributions(g)")
        sums = ",".join(f"sum(CASE WHEN kind='{field}' THEN 1 ELSE 0 END)" for field in ATTRIBUTIONS)
        balances = {}
        for g, a, b, *ns in db.execute(f"""SELECT counts.g,a,b,{sums}
            FROM counts LEFT JOIN attributions USING(g) GROUP BY counts.g,a,b"""):
            attribution = dict(zip(ATTRIBUTIONS, ns))
            assert b == a-attribution["missing"]+attribution["added"]+attribution["moved_in"]-attribution["moved_out"]-attribution["conflict_old"]+attribution["conflict_new"]
            balances[g] = dict(type="balance", group=json.loads(g), old_count=a, new_count=b,
                               alert=(a-b >= loss and 100*(a-b) >= percent*a), **attribution)
        kinds = Counter(event["type"] for event in events)
        summary = dict(type="summary", complete=True, old_rows=old_rows, new_rows=new_rows,
                       missing=kinds["missing"], added=kinds["added"], moved=kinds["moved"],
                       conflicts=kinds["conflict"], alerts=sum(r["alert"] for r in balances.values()))
        summary["ok"] = not (summary["missing"] or summary["conflicts"] or summary["alerts"])
        return events, balances, summary
    finally:
        db.close()


def arguments(cli, files, keys, groups, *, memory=1, loss=1, percent=0, cache=None, temp=None,
              heap_mib=None):
    result = ["node"]
    if heap_mib is not None:
        result += [f"--max-old-space-size={heap_mib}"]
    result += [str(cli), "csv", "diagnose", *map(str, files)]
    result += ["--external", "--memory-mib", str(memory)]
    for flag, columns in (("--key", keys), ("--group", groups)):
        for column in columns:
            result += [flag, column]
    result += ["--min-drop", str(loss), "--min-drop-percent", str(percent)]
    if cache is not None:
        result += ["--cache-dir", str(cache)]
    if temp is not None:
        result += ["--temp-dir", str(temp)]
    return result


def only_fields(actual, expected):
    assert {k: actual.get(k) for k in expected} == expected, (actual, expected)
    # Python equality otherwise conflates bool and integer.
    for field, value in expected.items():
        if isinstance(value, (bool, int)):
            assert type(actual[field]) is type(value), (field, actual[field], type(value))


def assert_report(stdout, stderr, status, expected, cache_hits=None):
    events, balances, expected_summary = expected
    assert status == int(not expected_summary["ok"]), (status, stdout[:1500], stderr[:1500], expected_summary)
    assert not stderr, stderr[:1500]
    payload = [json.loads(line) for line in stdout.splitlines()]
    assert payload and payload[-1].get("type") == "summary", stdout[-1500:]
    summary = payload.pop()
    only_fields(summary, expected_summary)
    if cache_hits is not None:
        only_fields(summary, dict(cache_hits=cache_hits))
    seen_balances = set()
    lookup = {(event["type"], packed(event["key"])): event for event in events}
    for record in payload:
        assert isinstance(record, dict), record
        event_type = record.get("type")
        if event_type in CHANGE_TYPES:
            identity = (event_type, packed(record["key"]))
            expected_event = lookup.pop(identity, None)
            assert expected_event is not None, ("unexpected/duplicate event", record)
            only_fields(record, expected_event)
        elif event_type == "balance":
            group = packed(record["group"])
            assert group in balances and group not in seen_balances, ("unexpected/duplicate balance", record)
            only_fields(record, balances[group])
            seen_balances.add(group)
        else:
            raise AssertionError(("unexpected JSONL record type", record))
    assert not lookup, ("missing events", lookup)
    required = {key for key, record in balances.items()
                if record["old_count"] != record["new_count"] or any(record[field] for field in ATTRIBUTIONS)}
    assert required <= seen_balances, ("missing group balances", required - seen_balances)
    return summary


def check(cli, files, keys=("id",), groups=("g",), *, memory=1, loss=1, percent=0,
          cache=None, cache_hits=None, temp=None, timeout=120):
    expected = oracle(files, keys, groups, loss, percent)
    result = subprocess.run(arguments(cli, files, keys, groups, memory=memory, loss=loss,
                                      percent=percent, cache=cache, temp=temp),
                            text=True, capture_output=True, encoding="utf-8", timeout=timeout)
    return assert_report(result.stdout, result.stderr, result.returncode, expected, cache_hits)


def write(file, header, rows, *, bom=False, reverse=False):
    with file.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\r\n")
        writer.writerow(header[::-1] if reverse else header)
        for row in rows:
            writer.writerow(row[::-1] if reverse else row)


def regression(cli, work):
    old, new = work / "old.csv", work / "new.csv"
    temp = work / "temp"
    temp.mkdir()
    keys, groups = ["租户", "id"], ["地区", "g"]
    header = [*keys, *groups, "notes"]
    original = [
        ["甲", "001", "北", "A", "quoted\r\nmultiline"],
        ["甲", "1", "北", "A", 'quote " and comma,'],
        ["乙", "001", "北", "A", "distinct tuple"],
        ["甲", "move", "西", "B", "row"],
        ["甲", "offset", "东", "C", "replaced"],
        ["甲", "vanish", "边", "D", "group gone"],
        ["甲", "dup", "北", "E", "one old"],
        ["甲", "olddup", "北", "E", "duplicate1"],
        ["甲", "olddup", "南", "E", "duplicate2\nquoted"],
        ["甲", "", "北", "E", "empty component"],
        ["", "blank", "东", "E", "empty first"],
        ["甲:a", "b", "x,y", "z", "tuple collision"],
        ["甲", "a:b", "x", "y,z", "tuple collision"],
        ["甲", "unicode😀", "😀", " ", "literal space is preserved"],
        ["甲", "a\nline", "a\r\nb", "\t", "multiline identity and group"],
    ]
    changed = [
        ["甲", "move", "北", "A", "move"],  # another missing identity is count offset
        ["甲", "increase", "东", "C", "replacement"],
        ["甲", "dup", "北", "E", "dupe1"],
        ["甲", "dup", "东", "E", "dupe2\r\nquoted"],
        original[1], original[2], original[7], original[9],
        original[11], original[12], original[13], original[14],
    ]
    write(old, header, original, bom=True)
    write(new, header, changed, reverse=True)
    first = check(cli, (old, new), keys, groups, temp=temp)
    assert first["missing"] == 3 and first["conflicts"] == 4 and first["moved"] == 1
    high_threshold = check(cli, (old, new), keys, groups, loss=100, percent=100, temp=temp)
    assert high_threshold["alerts"] == 0 and high_threshold["missing"] == first["missing"]

    # Pure reordering / non-key data edits must not trigger identity changes.
    header = ["id", "g", "notes"]
    rows = [["001", "A", "old\r\nnotes"], ["1", "A", "x"], ["2", "A", "x"]]
    write(old, header, rows)
    write(new, header, [rows[2], ["001", "A", "new"], rows[1]], bom=True, reverse=True)
    assert check(cli, (old, new), temp=temp)["ok"]

    # Exactly one out of three moves. The percent threshold is inclusive, and
    # a move-only decrease changes exit status even when no keys are missing.
    write(new, header, [rows[0], rows[1], ["2", "B", "x"]])
    assert check(cli, (old, new), loss=1, percent=33, temp=temp)["alerts"] == 1
    assert check(cli, (old, new), loss=1, percent=34, temp=temp)["ok"]
    assert check(cli, (old, new), loss=2, temp=temp)["ok"]
    write(new, header, [])
    assert check(cli, (old, new), temp=temp)["missing"] == 3
    write(old, header, [])
    assert check(cli, (old, new), temp=temp)["ok"]
    write(new, header, rows)
    assert check(cli, (old, new), temp=temp)["ok"]

    # Cache must be keyed by content, not merely a pathname, length or mtime.
    cache = work / "cache"
    cache.mkdir()
    write(old, header, rows, reverse=True)
    write(new, header, rows)
    check(cli, (old, new), cache=cache, cache_hits=0, temp=temp)
    check(cli, (old, new), cache=cache, cache_hits=2, temp=temp)
    info = new.stat()
    previous = new.read_bytes()
    mutated = previous.replace(b"2,A,x", b"9,A,x")
    assert mutated != previous and len(mutated) == len(previous)
    new.write_bytes(mutated)
    os.utime(new, ns=(info.st_atime_ns, info.st_mtime_ns))
    updated = check(cli, (old, new), cache=cache, cache_hits=1, temp=temp)
    assert updated["missing"] == updated["added"] == 1
    check(cli, (old, new), cache=cache, cache_hits=2, temp=temp)
    check(cli, (old, new), groups=("notes",), cache=cache, cache_hits=0, temp=temp)
    check(cli, (old, new), cache=cache, cache_hits=2, temp=temp)

    # Skewed groups and a record budget small enough to force multiple runs.
    # The large duplicated identity also checks that a conflict count is not
    # accidentally replaced by the number of buffered/example records.
    count = 26000
    old_rows = [[f"id{i:06}", "skew" if i < count-2 else "tiny", "x"] for i in range(count)]
    new_rows = old_rows[::-1]
    new_rows.pop(3)
    new_rows.extend([["HOT", f"group{i % 3}", "x"] for i in range(count)])
    old_rows.append(["HOT", "skew", "original"])
    write(old, header, old_rows)
    write(new, header, new_rows)
    skew = check(cli, (old, new), memory=1, temp=temp, timeout=180)
    assert skew["conflicts"] == 1 and skew["missing"] == 1

    def reject(command):
        result = subprocess.run(command, text=True, capture_output=True, encoding="utf-8", timeout=30)
        assert result.returncode == 2, (result.returncode, command, result.stdout[:500], result.stderr[:500])
        assert result.stderr, result
        for line in result.stdout.splitlines():
            assert json.loads(line).get("type") != "summary", result.stdout[-500:]

    # Force multiple UTF-8 spill chunks with long shared prefixes. Compare
    # actual changes and physical row spans with SQLite, including a conflict.
    suffixes = ['🌊', '\ue000', 'é', 'e\u0301', '北\r\n"南', '\u0001', '𐀀']
    wide = [["x" * 4000 + suffixes[i % len(suffixes)] + str(i), "old", "ok"]
            for i in range(300)]
    wide.extend([["中" * 23000, "old", "ok"], ["x" * 65536, "old", "ok"]])
    changed = [list(r) for r in reversed(wide[:-1])]
    changed[0][1] = "new"
    changed.extend([changed[-1], ["北🌊", "other", "ok"]])
    write(old, header, wide)
    write(new, header, changed)
    reject(arguments(cli, (old, new), ("id",), ("g",), memory=1, temp=temp))
    spans = check(cli, (old, new), memory=2, temp=temp)
    assert [spans[k] for k in ("missing", "added", "moved")] == [1, 1, 1]
    assert spans["conflicts"] == 1 and not list(temp.iterdir())

    # Distinct group cardinality can stress a separate external grouping stage.
    # A group moved to another existing group's tuple and several thousand
    # unrelated groups must not make event accounting dependent on sort order.
    count = 12000
    old_rows = [[f"id{i:05}", f"group{i:05}", "x"] for i in range(count)]
    new_rows = old_rows[::-1]
    new_rows[-1] = ["id00000", "group00001", "x"]
    write(old, header, old_rows)
    write(new, header, new_rows)
    cardinality = check(cli, (old, new), memory=1, temp=temp, timeout=180)
    assert cardinality["missing"] == 0 and cardinality["moved"] == cardinality["alerts"] == 1

    # Malformed inputs must not yield a complete success summary or an exit 1
    # (which would indicate a completed diagnosis with business findings).
    write(old, header, rows)
    invalids = [
        b"id,g,notes\r\n1,A,\"unterminated",
        b"id,g,notes\r\n1,A\r\n",
        b"id,g,notes\r\n1,,x\r\n",
        b"id,g,notes\r\n1,A,x,extra\r\n",
        b"id,g,notes\r\n1,A,\xff\r\n",
        b"id,id,notes\r\n1,A,x\r\n",
        b"",
    ]

    # Failure half-way through a pair must not poison the cache. A validated
    # baseline is resumable, even when supplied in the opposite role later.
    resume = work / "resume"
    new.write_bytes(invalids[0])
    reject(arguments(cli, (old, new), ("id",), ("g",), cache=resume, temp=temp))
    assert len(list(resume.glob("*/index.json"))) == 1
    write(new, header, rows[:2])
    check(cli, (old, new), cache=resume, cache_hits=1, temp=temp)
    check(cli, (new, old), cache=resume, cache_hits=2, temp=temp)
    cached = next(resume.glob("*/rows"))
    original = cached.read_bytes()
    cached.write_bytes(original.replace(b'"A"', b'"Z"', 1))
    assert cached.read_bytes() != original
    reject(arguments(cli, (old, new), ("id",), ("g",), cache=resume, temp=temp))
    check(cli, (old, new), temp=temp)
    for content in invalids:
        new.write_bytes(content)
        reject(arguments(cli, (old, new), ("id",), ("g",), temp=temp))
    write(new, header, rows)
    reject(arguments(cli, (old, new), ("unknown",), ("g",), temp=temp))
    reject(arguments(cli, (old, new), ("id",), ("unknown",), temp=temp))
    reject(arguments(cli, (old, new), ("id",), ("g",), loss=0, temp=temp))
    reject(arguments(cli, (old, new), ("id",), ("g",), percent=101, temp=temp))
    reject(arguments(cli, (old, new), ("id",), ("g",), memory=0, temp=temp))
    assert not list(temp.iterdir()), "temporary runs must be removed after success and error"
    return {"composite": first, "skew": skew, "cardinality": cardinality, "cache_refresh": updated, "snapshot_recovery": True, "cache_corruption_rejected": True, "invalid_cases": len(invalids)+7}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="moonfriction-diagnose-tests-") as directory:
        result = regression(args.cli.resolve(), Path(directory))
        print(json.dumps({"oracle": "Python csv + SQLite", "ok": True, **result}, indent=2))


if __name__ == "__main__":
    main()
