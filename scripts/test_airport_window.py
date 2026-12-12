#!/usr/bin/env python3
"""Replay a net-zero change in real OurAirports data. No credentials required."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from public_watch import COLUMNS, ROOT, check, prepare

BINARY = ROOT / "_build/native/release/build/examples/volume-scale/volume-scale.exe"
SOURCES = json.loads((ROOT / "examples/volume-scale/airports.json").read_bytes())
KIND = "small_airport"


def load_day(db, day, path):
    counts = Counter()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        check(next(reader) == COLUMNS, "unexpected airport columns")
        indexes = [COLUMNS.index(c) for c in ("id", "iso_country", "type", "name")]

        def rows():
            for row in reader:
                check(len(row) == len(COLUMNS), f"{path.name} line {reader.line_num}")
                key, country, kind, name = (row[i] for i in indexes)
                if kind == KIND:
                    counts[country] += 1
                yield day, key, country, kind, name

        db.executemany("INSERT INTO airports VALUES(?, ?, ?, ?, ?)", rows())
    sql = dict(db.execute("SELECT country, count(*) FROM airports "
                          "WHERE day=? AND kind=? GROUP BY country", (day, KIND)))
    check(sql == counts, f"CSV and SQL counts disagree for day {day}")
    return counts


def review(days, threshold):
    samples = [{"total": sum(counts.values()),
                "partitions": [{"group": [key], "count": value}
                               for key, value in sorted(counts.items())]} for counts in days]
    request = dict(previous=samples[:2], current=samples[2], min_history=2,
                   min_drop=threshold, mad_multiplier=3)
    result = json.loads(subprocess.check_output(
        [str(BINARY), "--review", json.dumps(request, separators=(",", ":"))]))
    check(result.get("ready") and result["history_size"] == 2, str(result))
    check(not result["total"]["alert"] and result["total"]["drop"] == 0 and
          result["total"]["observed"] == result["total"]["median"] == 42810, str(result))
    return result["drops"]


def changes(db, start, end):
    # Look up the original ID in the FULL snapshot, even if it left the category.
    return db.execute("""
        SELECT a.id, a.name, a.country, b.country, b.kind FROM airports a
        LEFT JOIN airports b ON a.id=b.id AND b.day=?
        WHERE a.day=? AND a.kind=? AND
              (b.id IS NULL OR a.kind<>b.kind OR a.country<>b.country)
        ORDER BY a.id
    """, (end, start, KIND)).fetchall()


def run(db, work, cache, offline):
    data = prepare(SOURCES, work, cache, "full", offline)
    db.execute("CREATE TABLE airports(day INTEGER, id TEXT, country TEXT, kind TEXT, "
               "name TEXT, PRIMARY KEY(day, id)) WITHOUT ROWID")
    days = [load_day(db, i, work / (info["commit"] + ".csv")) for i, info in enumerate(data)]
    totals = [sum(d.values()) for d in days]
    check(days[0] == days[1] and totals == [42810] * 3, "unexpected baseline or totals")
    delta = {k: days[2][k] - days[1][k] for k in sorted(days[1].keys() | days[2].keys())
             if days[1][k] != days[2][k]}
    leaving, entering = changes(db, 1, 2), changes(db, 2, 1)
    check(delta == {"US": -1, "UZ": 1}, f"unexpected country changes {delta}")
    check(leaving == [("16383", "Chael Airport", "US", "US", "closed")] and
          entering == [("613521", "Kunkhodzha Airport", "UZ", None, None)],
          f"unexpected ID transitions {leaving} {entering}")
    global_drops = review([{KIND: n} for n in totals], 1)
    drops = review(days, 1)
    control = review(days, 2)
    expected = [dict(group=[k], observed=days[2][k], median=days[1][k], mad=0,
                     drop=-v, alert=True) for k, v in delta.items() if v < 0]
    check(drops == expected and not control and not global_drops,
          f"volume mismatch: {global_drops}, {drops}, {control}")
    return dict(inputs=data, category=KIND, totals=totals, countries=len(days[-1]),
                country_counts={k: [d[k] for d in days] for k in delta},
                changes_columns=["id", "name", "country", "other_country", "other_type"],
                left_category=leaving, entered_category=entering, global_drops=global_drops,
                country_drops_min_1=drops, country_drops_min_2=control,
                interpretation="A classification change and a new ID, not proof of data loss.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "work/airport-cache")
    parser.add_argument("--offline", action="store_true", help="use only verified cached files")
    args = parser.parse_args()
    if not BINARY.is_file():
        parser.error("first run: moon build --target native --release examples/volume-scale")
    with tempfile.TemporaryDirectory() as folder, sqlite3.connect(":memory:") as db:
        print(json.dumps(run(db, Path(folder), args.cache, args.offline), indent=2))


if __name__ == "__main__":
    main()
