"""Reconstruct the single-score correction from two complete upstream commits."""

from argparse import ArgumentParser
import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
from pair_audit import download_locked

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples/pair-audit"
PAIR = ("2024-06-27", "Uruguay", "Bolivia")
OLDER = "c19881b46021d217355baa72566439a3436f5a23"
NEWER = "e2d26545024fa84c45b5d74d878f0a2632307428"


def extract(blob):
    result = io.StringIO(newline="")
    lines = []
    rows = []
    writer = csv.writer(result, lineterminator="\n")
    reader = csv.reader(io.StringIO(blob.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader)
    writer.writerow(header)
    line = reader.line_num + 1
    for row in reader:
        if len(row) != len(header):
            raise ValueError(("unexpected row width", line))
        if tuple(row[:3]) == PAIR:
            writer.writerow(row)
            lines.append([line, reader.line_num])
        rows.append(row)
        line = reader.line_num + 1
    return result.getvalue().encode(), lines, rows


def read(key):
    return json.loads((DATA / key).read_bytes())


def sha(b):
    return hashlib.sha256(b).hexdigest()


def sources(cache, download):
    ref = read("change.json")
    result, goals = [], []
    if [(s["commit"], s["file"]) for s in ref["sources"]] != [
        (commit, name) for commit in (OLDER, NEWER) for name in ("results.csv", "goalscorers.csv")
    ]:
        raise ValueError("Unexpected source identities")
    for r in ref["sources"]:
        file = cache / r["sha256"]
        if not file.exists() and download:
            url = f"https://raw.githubusercontent.com/martj42/international_results/{r['commit']}/{r['file']}"
            download_locked(url, r["sha256"], file)
        blob = file.read_bytes()
        if sha(blob) != r["sha256"]:
            raise ValueError("Cached snapshot mismatch")
        sample, lines, rows = extract(blob)
        if lines != r["lines"] or sample != (DATA / r["sample"]).read_bytes():
            raise ValueError("Source excerpt drift")
        (result if r["file"] == "results.csv" else goals).append(rows)
    if goals[0] != goals[1] or len(result[0]) != len(result[1]):
        raise ValueError("More than one fixture or the scorer table changed")
    different = [(i, a, b) for i, (a, b) in enumerate(zip(*result), start=2) if a != b]
    if len(different) != 1:
        raise ValueError("Unexpected number of edits")
    _, a, b = different[0]
    if tuple(a[:3]) != PAIR or a[:3] + a[4:] != b[:3] + b[4:] or [a[3], b[3]] != ["4", "5"]:
        raise ValueError("Unexpected score edit")
    calendar = read("cuts.json")["cuts"]
    first = next(c for c in calendar if c["month"] == "2024-06")
    gap = datetime.fromisoformat("2026-02-01T20:30:48+00:00") - datetime.fromisoformat(first["utc"])
    return dict(
        results=len(result[0]), goals=len(goals[0]), changed=1, june_snapshot_to_correction_days=gap.days
    )


def audit():
    metadata = read("change.json")
    for record in metadata["sources"]:
        if sha((DATA / record["sample"]).read_bytes()) != record["sample_sha256"]:
            raise ValueError("Modified excerpt")
    observed = []
    db = sqlite3.connect(":memory:")
    try:
        db.executescript("CREATE TABLE goals(d,l,r,team); CREATE TABLE master(d,l,r,a,b);")

        def rows(name):
            with (DATA / name).open(encoding="utf-8", newline="") as src:
                return list(csv.reader(src, strict=True))[1:]

        db.executemany("INSERT INTO goals VALUES(?,?,?,?)", [r[:4] for r in rows("goals.csv")])
        for snapshot in ["prior.csv", "fixed.csv"]:
            db.execute("DELETE FROM master")
            db.executemany("INSERT INTO master VALUES(?,?,?,?,?)", [r[:5] for r in rows(snapshot)])
            query = """SELECT CAST(a AS INTEGER),CAST(b AS INTEGER),sum(g.team=m.l),sum(g.team=m.r)
              FROM master m JOIN goals g USING(d,l,r) WHERE (d,l,r)=(?,?,?) GROUP BY d,l,r,a,b"""
            ((left, right, actual_l, actual_r),) = db.execute(query, PAIR)
            cmd = [
                "node",
                ROOT / "scripts/cli.mjs",
                "csv",
                "events",
                DATA / snapshot,
                DATA / "goals.csv",
                DATA / "goalscorers.json",
            ]
            child = subprocess.run(cmd, capture_output=True, timeout=20)
            if child.returncode != int((left, right) != (actual_l, actual_r)):
                raise ValueError(("unexpected exit", child.returncode, child.stderr[:200]))
            result = json.loads(child.stdout)
            (item,) = result["report"]["groups"]
            if (
                item["observed"] != [actual_l, actual_r]
                or item["declared"] != [left, right]
                or item["key"] != list(PAIR)
                or item["events"] != 5
                or not result["complete"]
            ):
                raise ValueError(("independent score mismatch", item))
            observed.append(
                dict(declared=item["declared"], observed=item["observed"], status=item["status"])
            )
        if [item["status"] for item in observed] != ["excess", "matched"]:
            raise ValueError("Unexpected audit outcome")
    finally:
        db.close()
    return dict(
        fixture=PAIR, versions=observed, verified_by="Python csv + SQLite", source=metadata["upstream"]
    )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    evidence = audit()
    if args.cache or args.download:
        evidence["whole_source"] = sources(args.cache or ROOT / "work/football-cache", args.download)
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
