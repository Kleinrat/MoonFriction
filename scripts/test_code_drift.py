"""Independent Python CSV + SQLite oracle for the code-drift CLI contract."""
import argparse
import csv
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OPTIONS = ("--code", "code", "--owner", "id", "--ref", "ref_code", "--expected", "expected_id")
# Python's default is 131072, below the CLI's permitted record length.
csv.field_size_limit(1_048_576)


def write_csv(path, header, rows, *, bom=False, terminator="\r\n"):
    with path.open("w", newline="", encoding="utf-8-sig" if bom else "utf-8") as stream:
        writer = csv.writer(stream, lineterminator=terminator)
        writer.writerow(header)
        writer.writerows(rows)


def files(work, name, before, after, refs, *, bom=False):
    directory = work / name
    directory.mkdir()
    paths = [directory / (part + ".csv") for part in ("before", "after", "references")]
    # Reorder the same dictionary columns on the two sides; reference columns
    # intentionally use different names. The unrelated note must not affect identity.
    write_csv(paths[0], ("code", "note", "id"),
              [(code, note, owner) for code, owner, note in before], bom=bom)
    write_csv(paths[1], ("id", "code", "note"),
              [(owner, code, note) for code, owner, note in after])
    write_csv(paths[2], ("note", "expected_id", "ref_code"),
              [(note, owner, code) for code, owner, note in refs], bom=bom)
    return paths


def read_csv(path, columns):
    # line_num measures physical lines (including any embedded quoted newlines).
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader)
        indexes = [header.index(column) for column in columns]
        end = reader.line_num
        for row in reader:
            start, end = end + 1, reader.line_num
            assert len(row) == len(header)
            yield tuple(row[position] for position in indexes) + (start, end)


def oracle(paths, limit):
    with sqlite3.connect(":memory:") as db:
        for side, path, columns in (
            ("before_dict", paths[0], ("code", "id")),
            ("after_dict", paths[1], ("code", "id")),
            ("refs", paths[2], ("ref_code", "expected_id")),
        ):
            # TEXT/BINARY, not numeric affinity: '001' and '1' are distinct.
            key_constraint = "PRIMARY KEY CHECK(code <> '')" if side != "refs" else ""
            owner_constraint = "CHECK(owner <> '')" if side != "refs" else ""
            db.execute(f"""CREATE TABLE {side}(
                code TEXT COLLATE BINARY NOT NULL {key_constraint},
                owner TEXT COLLATE BINARY NOT NULL {owner_constraint},
                lo INTEGER NOT NULL, hi INTEGER NOT NULL)""")
            db.executemany(f"INSERT INTO {side} VALUES (?, ?, ?, ?)", read_csv(path, columns))

        # Independent joins classify the complete set of references, while an
        # intersection query below independently enumerates every changed code.
        db.execute("""CREATE VIEW classified AS
            SELECT r.code, r.owner AS expected, r.lo, r.hi,
                   CASE
                       WHEN r.code = '' OR b.code IS NULL OR a.code IS NULL THEN 'unresolved'
                       WHEN b.owner = a.owner THEN 'stable'
                       WHEN r.owner = '' THEN 'unknown'
                       WHEN r.owner = b.owner THEN 'previous'
                       WHEN r.owner = a.owner THEN 'current'
                       ELSE 'other'
                   END AS kind
            FROM refs r LEFT JOIN before_dict b ON r.code=b.code
                        LEFT JOIN after_dict a ON r.code=a.code""")
        totals = dict(db.execute("SELECT kind, COUNT(*) FROM classified GROUP BY kind"))
        kinds = ("previous", "current", "other", "unknown")
        changes = []
        changed = db.execute("""SELECT b.code, b.owner, a.owner, b.lo, b.hi, a.lo, a.hi
            FROM before_dict b JOIN after_dict a ON b.code=a.code
            WHERE b.owner <> a.owner ORDER BY b.lo""")
        for code, before, after, b0, b1, a0, a1 in changed:
            counts = dict(db.execute(
                "SELECT kind, COUNT(*) FROM classified WHERE code=? GROUP BY kind", (code,)))
            assert not set(counts) - set(kinds)
            examples = db.execute(
                "SELECT lo, hi, expected, kind FROM classified WHERE code=? ORDER BY lo LIMIT ?",
                (code, limit))
            changes.append({
                "code": code, "before": before, "after": after,
                "before_lines": [b0, b1], "after_lines": [a0, a1],
                "references": sum(counts.values()),
                **{kind: counts.get(kind, 0) for kind in kinds},
                "examples": [{"lines": [lo, hi], "expected": expected, "kind": kind}
                             for lo, hi, expected, kind in examples],
            })
        report = dict(zip(("before_rows", "after_rows", "reference_rows"), (
            db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("before_dict", "after_dict", "refs"))))
        report.update(stable=totals.get("stable", 0),
                      unresolved=totals.get("unresolved", 0),
                      changed_references=sum(totals.get(kind, 0) for kind in kinds),
                      changes=changes)
        assert report["reference_rows"] == (
            report["stable"] + report["unresolved"] + report["changed_references"])
        assert report["changed_references"] == sum(c["references"] for c in changes)
        return {"ok": report["changed_references"] == 0, "complete": True, "report": report}


def launch(cli, paths, options):
    cmd = ["node", str(cli), "csv", "code-drift", *map(str, paths), *map(str, options)]
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", timeout=30)


def verify(cli, paths, *, limit=None, equals=False):
    expected = oracle(paths, 5 if limit is None else limit)
    options = list(OPTIONS)
    if limit is not None:
        options += ["--max-examples", str(limit)]
    if equals:
        options = [f"{option}={value}" for option, value in zip(options[::2], options[1::2])]
    run = launch(cli, paths, options)
    status = 0 if expected["ok"] else 1
    assert run.returncode == status, (paths[0].parent.name, limit, status, run.returncode,
                                      run.stdout[:500], run.stderr[:500])
    assert not run.stderr.strip(), run.stderr[:500]
    actual = json.loads(run.stdout)
    assert actual == expected, (paths[0].parent.name, limit, actual, expected)
    return expected["report"]


def rejected(cli, paths, options=OPTIONS, label=""):
    run = launch(cli, paths, options)
    assert run.returncode == 2, (label, run.returncode, run.stdout[:500], run.stderr[:500])
    assert not run.stdout.strip(), (label, run.stdout[:500])
    result = json.loads(run.stderr)
    assert result.get("ok") is False and result.get("complete") is False, (label, result)
    assert isinstance(result.get("message"), str) and result["message"].strip(), (label, result)
    assert "report" not in result, (label, result)


def fixed_cases(cli, work):
    # A quote, comma, long UTF-8 text and embedded newlines in an ignored column
    # must leave data identity and physical source row locations intact.
    huge = "x" * 170000 + ', "跨块备注"\nsecond line'
    before = [
        ("001", "A", huge),
        ("1", "S", "stable"),
        ("reuse", "共享", 'old "quoted"\nline'),
        ("same-owner", "共享", ""),
        ("old-only", "gone", ""),
        ("zero-ref", "old", ""),
        ("e\u0301", "decomposed", ""),
        ("é", "composed", ""),
        (" ", " ", ""),
        ("😀", "old\nvalue", ""),
        ('quote,"code"', 'before,"owner"', ""),
    ]
    after = [
        ("zero-ref", "new", ""),
        ("1", "S", ""),
        ("001", "B", 'quoted\n"remark"'),
        ("reuse", "A", ""),
        ("same-owner", "共享", ""),
        ("new-only", "new", ""),
        ("é", "composed", ""),
        ("e\u0301", "different", ""),
        (" ", "  ", ""),
        ("😀", "new\nvalue", ""),
        ('quote,"code"', 'after,"owner"', ""),
    ]
    refs = [
        ("001", "A", huge),
        ("reuse", "共享", ""),
        ("001", "B", ""),
        ("001", "", ""),
        ("001", " ", ""),
        ("001", "A", ""),
        ("001", "B", ""),
        ("001", "A", ""),
        ("reuse", "A", ""),
        ("reuse", "S", ""),
        ("reuse", "", ""),
        ("1", "unrelated", ""),
        ("same-owner", "", ""),
        ("old-only", "gone", ""),
        ("new-only", "new", ""),
        ("missing", "", ""),
        ("", "A", ""),
        (" 001", "A", ""),
        ("001 ", "A", ""),
        ("e\u0301", "decomposed", ""),
        ("é", "decomposed", ""),
        (" ", " ", ""),
        (" ", "  ", ""),
        ("😀", "old\nvalue", ""),
        ("😀", "new\nvalue", ""),
        ('quote,"code"', 'after,"owner"', ""),
    ]
    paths = files(work, "mixed", before, after, refs, bom=True)
    for limit in (None, 0, 1, 2, 12):
        report = verify(cli, paths, limit=limit, equals=(limit == 2))
        assert (report["stable"], report["unresolved"], report["changed_references"]) == (3, 6, 17)
        first = report["changes"][0]
        assert first["code"] == "001" and first["before_lines"] == [2, 3]
        assert first["after_lines"] == [4, 5] and first["references"] == 7
        assert first["examples"][:1] == ([] if limit == 0 else [
            {"lines": [2, 3], "expected": "A", "kind": "previous"}])
        assert any(c["code"] == "zero-ref" and c["references"] == 0 for c in report["changes"])
    # No actual changed-code reference => success even with unresolved rows
    # or unreferenced changes; header-only tables are valid on either side.
    specs = [
        ("stable-and-unresolved", [("001", "P", "")], [("001", "P", "")],
         [("001", "wrong", ""), ("", "", ""), ("missing", "", "")]),
        ("unreferenced-drift", [("changed", "x", "")], [("changed", "y", "")],
         [("missing", "", "")]),
        ("no-dicts", [], [], [("unknown", "expected", ""), ("", "", "")]),
        ("no-before", [], [("new-only", "X", "")], [("new-only", "X", "")]),
        ("no-after", [("old-only", "X", "")], [], [("old-only", "X", "")]),
        ("no-refs", [("A", "x", "")], [("A", "y", "")], []),
        ("empty-all", [], [], []),
    ]
    for name, b, a, r in specs:
        report = verify(cli, files(work, name, b, a, r))
        assert report["changed_references"] == 0
    return 5 + len(specs)


def seeded_cases(cli, work):
    for seed in (19, 7, 806):
        rng = random.Random(seed)
        codes = ["001", "1", "0001", "☀", "ß", "e\u0301", "é", " x ", "x", ",", "中"] + [
            f"{i:04d}" for i in range(11, 43)]
        owners = ["A", "a", "共有", "😀", "  ", "0", "000", "A\nB"]
        before, after = {}, {}
        for code in codes:
            if rng.randrange(5):
                before[code] = rng.choice(owners)
            if rng.randrange(5):
                after[code] = (before[code] if code in before and rng.random() < .5
                               else rng.choice(owners))
        def entries(mapping):
            rows = [(code, owner, rng.choice(["", "note", '"mixed,\nline"']))
                    for code, owner in mapping.items()]
            rng.shuffle(rows)
            return rows
        refs = []
        for i in range(91):
            code = rng.choice(codes + ["", "unknown", "unknown "])
            owner = rng.choice([before.get(code, ""), after.get(code, ""), "",
                                rng.choice(owners), "other"])
            refs.append((code, owner, "test\nrow" if i % 7 == 0 else ""))
        paths = files(work, f"random-{seed}", entries(before), entries(after), refs)
        verify(cli, paths, limit=seed % 7)
    return 3


def malformed_cases(cli, work):
    paths = files(work, "validation", [("A", "X", "")], [("A", "Y", "")], [("A", "X", "")])
    errors = 0
    for index in (0, 1):
        source = paths[index]
        baseline = source.read_bytes()
        for label, rows in (
            ("empty-code", [("", "X")]),
            ("empty-owner", [("A", "")]),
            ("duplicate-identical-code", [("A", "X"), ("A", "X")]),
            ("duplicate-conflicting-code", [("A", "X"), ("A", "Y")]),
        ):
            write_csv(source, ("code", "id"), rows)
            rejected(cli, paths, label=f"{index}-{label}")
            errors += 1
        source.write_bytes(baseline)

    for index in (0, 1, 2):
        source = paths[index]
        original = source.read_bytes()
        header = b"code,id,note\n" if index < 2 else b"ref_code,expected_id,note\n"
        invalid = [
            ("missing-header", b""),
            ("missing-column", b"unknown,unknown2\nA,X\n"),
            ("duplicate-header", header.rstrip(b"\n") + b",note\n"),
            ("missing-cell", header + b"A,X\n"),
            ("extra-cell", header + b"A,X,note,unexpected\n"),
            ("unterminated-quote", header + b'A,X,"unterminated\n'),
            ("non-delimiter-after-quote", header + b'A,X,"closed"tail\n'),
            ("invalid-utf8", header + b"A,X,\xff\n"),
        ]
        # Exceed the maximum record size in an unrelated column. A valid long
        # quoted multiline record is independently exercised by fixed_cases.
        if index == 2:
            invalid.append(("oversize-record", header + b"A,X," + b"x" * 300000 + b"\n"))
        for label, contents in invalid:
            source.write_bytes(contents)
            rejected(cli, paths, label=f"{index}-{label}")
            errors += 1
        source.write_bytes(original)

    for i in range(0, len(OPTIONS), 2):
        rejected(cli, paths, options=OPTIONS[:i] + OPTIONS[i + 2:], label="missing-" + OPTIONS[i])
        rejected(cli, paths, options=OPTIONS[:i + 1] + ("absent",) + OPTIONS[i + 2:],
                 label="missing-column-" + OPTIONS[i])
        errors += 2
    rejected(cli, paths, options=("--code", "code", "--owner", "code", *OPTIONS[4:]),
             label="same-dictionary-column")
    rejected(cli, paths, options=(*OPTIONS[:6], "--expected", "ref_code"),
             label="same-reference-column")
    rejected(cli, paths, options=(*OPTIONS, "--max-examples", "-1"),
             label="negative-sample-cap")
    rejected(cli, paths, options=(*OPTIONS, "--max-examples", "1.5"),
             label="fractional-sample-cap")
    return errors + 4


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        print(json.dumps({"fixed": fixed_cases(args.cli, work),
                          "seeded": seeded_cases(args.cli, work),
                          "malformed": malformed_cases(args.cli, work)}))
