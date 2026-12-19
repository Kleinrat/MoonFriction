"""Validate a locked, historical Grand Prix projection with and without an independent rule."""

from argparse import ArgumentParser
import csv
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from pair_audit import download_locked

ROOT = Path(__file__).resolve().parents[1]
GP = ROOT / "examples/pair-audit/grand-prix"
HIST = ROOT / "examples/corrections/sports"
LOCK = {
    "protocol.json": "60a757de5b02cf061c16a5efdf1f40bd1a95f92406833041aca04953db4dd6f4",
    "source-lock.json": "ddbf201ff518dae8b5919a66ce002342924253002ee2b60eb4992bd45ce59631",
    "races.csv": "22081a8f54233c2b9d2356976c4f9540eba87ea5b2875298e28ed8c7d223f4d6",
    "schedule.csv": "0750733e337238292a4e5348cd689279682387bc2bbec9246f53b197bd9f102b",
}
MONACO = "2026-06-monaco"


def require(check, detail):
    if not check:
        raise ValueError(detail)


def read(path):
    with path.open("r", encoding="utf8", newline="") as reader:
        return list(csv.reader(reader, strict=True))


def rebuild(cache, download, config):
    entries = json.loads((GP / "source-lock.json").read_bytes())
    require(len(entries) == len(set(r["race"] for r in entries)) == 30, "Race manifest changed")
    result = []
    for row in entries:
        event = row["race"]
        year, number = event.split("-", 1)
        name = row["name"]
        require(
            name == f"src/data/seasons/{year}/races/{number}/race-results.yml"
            and re.fullmatch(r"202[56]-[0-9]{2}-[a-z-]+", event),
            name,
        )
        key = cache / row["sha256"]
        if download and not key.exists():
            url = f"https://raw.githubusercontent.com/f1db/f1db/{config['before']}/{name}"
            download_locked(url, row["sha256"], key)
        raw = key.read_bytes()
        require(sha256(raw).hexdigest() == row["sha256"], key)
        # These exact documents store the three columns as plain scalars.
        ids = set()
        for part in re.split(r"(?m)^- position: ", raw.decode("utf8"))[1:]:
            rank = part.splitlines()[0]
            if not rank.isdecimal() or int(rank) not in range(1, 11):
                continue
            (driver,) = re.findall(r"(?m)^  driverId: ([a-z0-9-]+)$", part)
            (points,) = re.findall(r"(?m)^  points: ([0-9]+)$", part)
            ids.add(driver)
            result.append([event, driver, rank, points])
        require(len(ids) == 10, event)
    require(result == read(GP / "races.csv")[1:], "Input files no longer reproduce projection")


def score(decisions, labels, universe):
    require(labels <= universe, "Label scope")
    tp = len(labels & decisions)
    fp = len((universe - labels) & decisions)
    fn = len(labels - decisions)
    tn = len(universe) - tp - fp - fn
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        false_positive_rate=fp / (fp + tn) if fp + tn else None,
        missed_rate=fn / (fn + tp) if fn + tp else None,
    )


def moon(manifest, mode):
    run = subprocess.run(
        ["node", ROOT / "scripts/cli.mjs", mode, manifest], capture_output=True, timeout=60
    )
    require(run.returncode in (0, 1), run.stderr[:200])
    data = json.loads(run.stdout)
    issues = data["errors"]
    require(
        data.get("complete", True)
        and data["ok"] == (not issues) == (run.returncode == 0)
        and data.get("error_count", len(issues)) == len(issues),
        data,
    )
    for e in issues:
        require(
            e["code"] == "foreign-key"
            and e["resource"] == "races"
            and e["source"] == dict(path="races.csv", startLine=e["row"] + 1, endLine=e["row"] + 1),
            e,
        )
    return sorted(e["row"] + 1 for e in issues)


def external(manifest):
    import frictionless
    import duckdb

    require(
        version("frictionless") == "5.21.0" and duckdb.__version__ == "1.3.2", "See docs/EVENT-AUDIT.md"
    )
    ref = frictionless.Package(str(manifest)).validate()
    issues = [e for task in ref.tasks for e in task.errors]
    require(ref.valid == (not issues) and all(e.type == "foreign-key" for e in issues), ref)
    lines = sorted(e.row_number for e in issues)
    with duckdb.connect() as db:
        other = db.execute(
            """WITH race AS
            (SELECT row_number() OVER () + 1 AS physical, position,points
             FROM read_csv(?,header=true,parallel=false))
            SELECT physical FROM race ANTI JOIN read_csv(?,header=true,parallel=false)
            USING (position,points) ORDER BY physical""",
            [str(manifest.parent / "races.csv"), str(manifest.parent / "schedule.csv")],
        ).fetchall()
    require(lines == [x for (x,) in other], (lines, other))
    return lines


def evaluate(references):
    for file, expected in LOCK.items():
        require(sha256((GP / file).read_bytes()).hexdigest() == expected, file)
    protocol = json.loads((GP / "protocol.json").read_bytes())
    subprocess.run([sys.executable, HIST / "rebuild.py"], check=True, capture_output=True)
    schedule = read(GP / "schedule.csv")
    require(
        schedule[1:] == [[str(i), str(p)] for i, p in enumerate(protocol["points"], 1)],
        "FIA schedule drift",
    )
    full = read(GP / "races.csv")
    header, rows = full[0], full[1:]
    require(len(rows) == 300 and len({r[0] for r in rows}) == 30, "Scope changed")
    require([r[1:] for r in rows if r[0] == MONACO] == read(HIST / "before.csv")[1:], "Wrong parent")
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Path(tmp) / "datapackage.json"
        (manifest.parent / "schedule.csv").write_bytes((GP / "schedule.csv").read_bytes())
        package = json.loads((GP / "datapackage.json").read_bytes())
        baseline = json.loads((GP / "datapackage.json").read_bytes())
        del baseline["resources"][1]["schema"]["foreignKeys"]

        def predict(records, plan):
            with (manifest.parent / "races.csv").open("w", encoding="utf8", newline="") as file:
                csv.writer(file, lineterminator="\n").writerows([header] + records)
            manifest.write_bytes(json.dumps(plan).encode())
            lines = moon(manifest, "validate")
            require(lines == moon(manifest, "validate-external"), "External disagreement")
            if references and plan is package:
                require(lines == external(manifest), "Independent disagreement")
            return lines

        basic = predict(rows, baseline)
        lines = predict(rows, package)
        frozen = {tuple(rows[n - 2][:2]) for n in lines}
        # Labels only enter after scoring the unchanged input.
        fixes = {r[0]: r for r in read(HIST / "after.csv")[1:]}
        held = [(race, driver) for race, driver, *_ in rows if race == MONACO]
        after = [[r[0], *fixes[r[1]]] if r[0] == MONACO else r for r in rows]
        changed = {tuple(a[:2]) for a, b in zip(rows, after) if a != b}
        require(changed == {(MONACO, "liam-lawson"), (MONACO, "arvid-lindblad")}, changed)
        require(not basic and not predict(after, package), "Unexpected baseline or post-edit result")
        require(len(frozen) == len(lines) and frozen == changed, "Mismatch with the June edit")
    return dict(
        parent=protocol["before"],
        correction=protocol["after"],
        races=30,
        rows=len(rows),
        source_lines=lines,
        post_edit_lines=[],
        labelled_scope="2026 Monaco P1-P10, June snapshot only",
        scores={
            "rank_and_value_only": score(set(), changed, set(held)),
            "composite_fk": score(frozen, changed, set(held)),
        },
        other_rows=len(rows) - len(held),
        other_alerts=len(frozen - set(held)),
        row_count_change=len(after) - len(rows),
        compared_keys=len(changed),
        references=["Frictionless 5.21.0", "DuckDB 1.3.2"] if references else [],
    )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--reference", action="store_true")
    args = parser.parse_args()
    report = evaluate(args.reference)
    if args.reference:
        require(
            report == json.loads((ROOT / "docs/benchmarks/grand-prix.json").read_bytes()),
            "Archived report drift",
        )
    if args.cache or args.download:
        rebuild(
            args.cache or ROOT / "work/gp-cache",
            args.download,
            json.loads((GP / "protocol.json").read_bytes()),
        )
    print(json.dumps(report, indent=2))
