"""Replay pinned OurAirports revisions through separate CLI processes and verify in SQLite."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

import indexed_monitor as monitor
from public_watch import ROOT, check, prepare
from test_airport_window import SOURCES, load_day


def changes(db, day):
    # The application tracks ID, country, type and name. Differences in
    # unrelated columns (e.g. homepage) do not produce a business update.
    return db.execute("""
        SELECT a.id, a.kind, a.country, a.name FROM airports a
        LEFT JOIN airports old ON old.day=? AND old.id=a.id
        WHERE a.day=? AND (old.id IS NULL OR old.kind!=a.kind
                            OR old.country!=a.country OR old.name!=a.name)
        ORDER BY a.id
    """, (day - 1, day))


def removed(db, day):
    return [[key] for key, in db.execute("""
        SELECT id FROM airports WHERE day=? EXCEPT
        SELECT id FROM airports WHERE day=? ORDER BY id
    """, (day - 1, day))]


def invoke(path, *args, damaged=False):
    p = subprocess.run([sys.executable, '-B', monitor.__file__, path, *args],
                       capture_output=True, timeout=180)
    if damaged:
        check(p.returncode == 2 and not p.stdout and b'inventory mismatch' in p.stderr,
              f"unexpected damaged-store result: {p.returncode}, {p.stderr[:200]}")
        return p.returncode
    check(p.returncode == 0, f"CLI failed: {p.stderr[:300]}")
    return json.loads(p.stdout)


def cross_check(db, path, day, report):
    counts = {(k, c): n for k, c, n in db.execute("""
        SELECT kind, country, count(*) FROM airports WHERE day=? GROUP BY kind,country
    """, (day,))}
    sample = report["sample"]
    check(sample["total"] == sum(counts.values()), "wrong day total")
    check(sample["partitions"] == [dict(group=list(k), count=n) for k, n in sorted(counts.items())],
          "wrong country/type breakdown")
    # Compare every stored business value to the complete original publication.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as store:
        actual = store.execute("SELECT k, v FROM items WHERE kind='row'")
        db.execute("DELETE FROM mirror")
        def unpack():
            for key, raw in actual:
                row = json.loads(raw)
                check([json.loads(key)[0]] == row["key"], "mismatched key")
                yield row["key"][0], *row["group"], row["values"][0]
        db.executemany("INSERT INTO mirror VALUES(?,?,?,?)", unpack())
    source = "SELECT id,kind,country,name FROM airports WHERE day=?"
    target = "SELECT id,kind,country,name FROM mirror"
    for first, last in [(source, target), (target, source)]:
        check(db.execute(first + " EXCEPT " + last + " LIMIT 1", (day,)).fetchone() is None,
              "incremental records differ from full snapshot")
    return len(counts)


def replay(db, work, cache, offline):
    files = prepare(SOURCES, work, cache, "full", offline)
    db.execute("CREATE TABLE airports(day INTEGER, id TEXT, country TEXT, kind TEXT, "
               "name TEXT, PRIMARY KEY(day,id)) WITHOUT ROWID")
    db.execute("CREATE TABLE mirror(id TEXT PRIMARY KEY, kind TEXT,country TEXT,name TEXT)")
    path, request = work/"current.sqlite", work/"batch.json"
    outcome = dict(inputs=files, columns=["id", "type", "iso_country", "name"], days=[])
    receipt, sequence = monitor.ZERO, 0
    for day, info in enumerate(files):
        load_day(db, day, work/(info['commit']+'.csv'))
        delta = changes(db, day)
        revision, checked = 0, 0
        # Split only the bootstrap input. A new period is scored as one unit.
        while True:
            rows = delta.fetchmany(5000) if day == 0 else delta.fetchall()
            if not rows and revision:
                break
            puts = [dict(key=[key], group=[kind, country], values=[name])
                    for key, kind, country, name in rows]
            batch = dict(period=day + 1, revision=revision, puts=puts, deletes=removed(db, day) if day else [],
                         links=[], unlinks=[])
            request.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
            args = ("--apply", request, "--expected", str(sequence), "--expected-receipt", receipt)
            if day == 2:
                # Fault injection affects a disposable copy, never the public source.
                damaged = work/"missing.sqlite"
                with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(damaged)) as copy:
                    source.backup(copy)
                    deleted = copy.execute("DELETE FROM items WHERE kind='row' AND k=?", ('["16383"]',))
                    check(deleted.rowcount == 1, "injection did not delete the expected ID")
                    copy.commit()
                code = invoke(damaged, *args, damaged=True)
                with closing(sqlite3.connect(damaged)) as copy:
                    check(copy.execute("SELECT seq FROM cursor").fetchone() == (sequence,),
                          "failed submission changed the sequence")
                outcome["simulated_deletion"] = dict(id="16383", exit_code=code, unchanged_sequence=sequence)
            result = invoke(path, *args)
            sequence += 1
            check(result["sequence"] == sequence, "out-of-order commit")
            receipt = result["receipt"]
            report, = result["reports"]
            checked += report["checked_rows"]
            revision += 1
            if day:
                break
        groups = cross_check(db, path, day, report)
        audit = invoke(path, "--audit")
        check(audit["receipt"] == receipt and audit["indexed"]["row"] == report["sample"]["total"],
              "inconsistent audit receipt")
        outcome["days"].append(dict(utc=info["utc"], rows=report["sample"]["total"], groups=groups,
                                    checked_rows=checked, commits=revision, status=report["status"],
                                    evidence=report["evidence"], receipt=receipt))
    check([d["checked_rows"] for d in outcome["days"]] == [86505, 4, 10], "unexpected updates")
    check([d["status"] for d in outcome["days"]] == ["warming_up", "warming_up", "alert"],
          "unexpected statuses")
    issue, = report["evidence"]
    check(issue["kind"] == "volume_drop" and issue["group"] == ["small_airport", "US"] and
          issue["volume"]["median"] == 15215 and issue["volume"]["observed"] == 15214,
          "wrong classification change")
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT/"work/airport-cache")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if not monitor.EXE.is_file():
        parser.error("first run: moon build --target native --release examples/indexed-monitor")
    with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as db:
        print(json.dumps(replay(db, Path(tmp), args.cache, args.offline), indent=2))


if __name__ == "__main__":
    main()
