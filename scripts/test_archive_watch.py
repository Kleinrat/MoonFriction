"""Thirty retrospective route-day comparisons. No external Python packages."""
import argparse
import csv
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RULE = ROOT / "docs/benchmarks/archive-watch-rule.json"
RULE_HASH = "47c3c69a931fe8d75e80c347bd01ba7398f9edc1e70686d8f536dbb3fef3fa5f"
EXPECTED = ROOT / "docs/benchmarks/archive-watch.json"
FILE = "nycflights13-0.0.3.tar.gz"
URL = ("https://files.pythonhosted.org/packages/a1/6a/"
       "ce6fe2de399a54e1fc4c4b60c61987854974b936bab6d0f6444bc76939db/" + FILE)
START = date(2013, 1, 1)
DAYS = [(START + timedelta(days=i)).isoformat() for i in range(37)]
LAGS = {"same_weekday": 7, "previous_day": 1}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load(cache, download):
    raw = RULE.read_text(encoding="utf-8").encode()  # normalize checkout line endings
    check(sha256(raw).hexdigest() == RULE_HASH, "changed archive watch protocol")
    expected = json.loads(raw)["archive_sha256"]
    path = cache / FILE
    if not path.exists():
        check(download, f"missing {path}, run with --download")
        with urlopen(URL, timeout=90) as stream:
            data = stream.read(8717408)
        check(sha256(data).hexdigest() == expected, "download checksum mismatch")
        cache.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data)
    data = path.read_bytes()
    check(sha256(data).hexdigest() == expected, "cache checksum mismatch")
    # Never unpack to disk, install or import the data distribution.
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        member = archive.extractfile("nycflights13-0.0.3/nycflights13/data/flights.csv.zip")
        with ZipFile(io.BytesIO(member.read())) as zipped:
            return zipped.read("flights.csv")


def visible(raw):
    days = {d: set() for d in DAYS}
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
    for row in reader:
        d = date(int(row["year"]), int(row["month"]), int(row["day"])).isoformat()
        if d in days and row["dep_time"].lower() not in ("", "na", "nan"):
            days[d].add((row["origin"], row["dest"]))
    return days


def compare(old, new):
    command = ["node", ROOT / "scripts/cli.mjs", "csv", "diff", old, new,
               "--key", "origin", "--key", "dest"]
    result = json.loads(subprocess.check_output(command, timeout=60))
    check(result.get("ok") is True and result.get("complete") is True,
          f"incomplete diff {old.name} -> {new.name}")
    return result["report"]


def freeze(days, work):
    paths = {}
    reports = {}
    decisions = {}
    for i, d in enumerate(DAYS):
        paths[d] = work / (d + ".csv")
        with paths[d].open("w", encoding="utf-8", newline="") as stream:
            out = csv.writer(stream, lineterminator="\n")
            out.writerow(["origin", "dest"])
            out.writerows(sorted(days[d]))
        if i < 7:
            continue
        decisions[d] = {}
        for method, lag in LAGS.items():
            old = DAYS[i - lag]
            report = compare(paths[old], paths[d])
            reports[old, d] = report
            decisions[d][method] = sorted(item["key"] for item in report["removed"])
    return reports, decisions


def oracle(raw, db):
    # Parse a second time, including the flight rows omitted from CLI input.
    db.execute("CREATE TABLE flights(d TEXT, origin TEXT, dest TEXT, dep_time TEXT NOT NULL)")
    reader = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
    fields = next(reader)
    check(fields[:4] == ["year", "month", "day", "dep_time"] and
          fields[12:14] == ["origin", "dest"], "unexpected source columns")
    for row in reader:
        d = "%04d-%02d-%02d" % tuple(map(int, row[:3]))
        if DAYS[0] <= d <= DAYS[-1]:
            check(d in DAYS and len(row) == len(fields) and
                  all(re.fullmatch("[A-Z]{3}", key) for key in row[12:14]),
                  f"invalid source row at line {reader.line_num}")
            db.execute("INSERT INTO flights VALUES (?,?,?,?)", (d, row[12], row[13], row[3]))
    check([d for d, in db.execute("SELECT DISTINCT d FROM flights ORDER BY d")] == DAYS,
          "missing calendar date")
    db.executescript("""
        CREATE TABLE routes AS
          SELECT d, origin, dest, MAX(lower(dep_time) NOT IN ('','na','nan')) AS seen
          FROM flights GROUP BY d, origin, dest;
        CREATE TABLE observed AS
          SELECT d, origin, dest,
                 1 + row_number() OVER (PARTITION BY d ORDER BY origin, dest) AS line
          FROM routes WHERE seen = 1;
        CREATE UNIQUE INDEX lookup_day ON observed(d, origin, dest);
    """)


def verify(db, old, new, report):
    def only(a, b):
        return [dict(key=[origin, dest], lines=[line, line], values=dict(origin=origin, dest=dest))
                for origin, dest, line in db.execute("""
                    SELECT origin, dest, line FROM observed a
                    WHERE d=? AND NOT EXISTS (
                      SELECT 1 FROM observed b
                      WHERE b.d=? AND b.origin=a.origin AND b.dest=a.dest
                    ) ORDER BY line
                """, (a, b))]

    def size(day):
        return db.execute("SELECT count(*) FROM observed WHERE d=?", (day,)).fetchone()[0]

    removed = only(old, new)
    expected = dict(old_rows=size(old), new_rows=size(new), added=only(new, old),
                    removed=removed, unchanged=size(old) - len(removed), changed=[],
                    conflicts=[], columns_added=[], columns_removed=[])
    check(report == expected, f"CLI disagrees with SQLite for {old} -> {new}")


def score(db, decisions):
    # A route can be absent from both lagged snapshots and still be positive.
    labels = db.execute("""
        WITH universe(d, origin, dest) AS (
          SELECT d, origin, dest FROM routes
          UNION SELECT date(d, '+1 day'), origin, dest FROM observed
          UNION SELECT date(d, '+7 days'), origin, dest FROM observed
        )
        SELECT d, origin, dest, COALESCE(seen=0, 0)
        FROM universe LEFT JOIN routes USING(d,origin,dest)
        WHERE d BETWEEN ? AND ? ORDER BY d,origin,dest
    """, (DAYS[7], DAYS[-1])).fetchall()
    eligible = {r[:3] for r in labels}
    positive = {r[:3] for r in labels if r[3]}
    scores = {}
    for method in LAGS:
        alerts = {(d, *key) for d, groups in decisions.items() for key in groups[method]}
        check(alerts <= eligible, "unknown alert key")
        tp = len(alerts & positive)
        scores[method] = dict(tp=tp, fp=len(alerts - positive), fn=len(positive - alerts),
                              tn=len(eligible - alerts - positive),
                              precision=round(tp / len(alerts), 6) if alerts else None,
                              recall=round(tp / len(positive), 6) if positive else None)
    return dict(route_days=len(eligible), labels_sha256=digest(labels), proxy_unknown=0,
                actual_delivery_error_unknown=len(eligible), **scores)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "work/archive-watch")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--freeze-only", action="store_true", help="print decisions without scoring")
    args = parser.parse_args()
    raw = load(args.cache, args.download)
    with TemporaryDirectory() as work:
        reports, decisions = freeze(visible(raw), Path(work))
    fingerprint = digest(decisions)
    if args.freeze_only:
        print(json.dumps(dict(decisions_sha256=fingerprint, decisions=decisions), indent=2))
        return
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    check(fingerprint == expected["decisions_sha256"],
          "decision digest differs from frozen run")
    with closing(sqlite3.connect(":memory:")) as db:
        oracle(raw, db)
        for (old, new), report in reports.items():
            verify(db, old, new, report)
        summary = dict(rule_sha256=RULE_HASH, decisions_sha256=fingerprint,
                       periods=len(decisions), comparisons=len(reports),
                       input_rows=db.execute("SELECT count(*) FROM flights").fetchone()[0],
                       **score(db, decisions))
    check(summary == expected, "route-day scores differ from reference")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
