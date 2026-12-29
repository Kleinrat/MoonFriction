"""Offline, standalone consumer of the native CLI. See docs/CONSUMER-AIRPORTS.md."""
import argparse
import csv
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
from statistics import median
import subprocess
import sys
import tempfile
import time

# UTC day, upstream commit, full airports.csv SHA-256, regional CSV SHA-256.
# From examples/public-watch/sources.json. No source tree needed at runtime.
PINS = [
    ("2026-12-10", "c1720553ddbf2cb743b1ddc01b5092f9a0e59a79",
     "16fa58e84f97f57cbaf4ca3197943df41226627229c01b9c4993d00b037cfb41",
     "11d7d43949567e577cbe5c9f72e69f46510aaea6c88e326c17c9fc14bf82781b"),
    ("2026-12-11", "b025de815aa02d2f0e4de740fb469f73d130e5ce",
     "fc01f53f6bf92a1082836cc6d0c80d4cb35182c8003555f4e56ec60c90765921",
     "11d7d43949567e577cbe5c9f72e69f46510aaea6c88e326c17c9fc14bf82781b"),
    ("2026-12-12", "921b4612fbd9266d07851c8f959ccb7da37b51b3",
     "2453e1ad6da3d7c9388bb43280b61b5a471768c26c79bb97f3716893a43c354a",
     "b026e5b633cf0e824fcc6e68b001c550567c082277effafbe94ebd19078ad76b"),
]
COLUMNS = ("id ident type name latitude_deg longitude_deg elevation_ft continent iso_country "
           "iso_region municipality scheduled_service icao_code iata_code gps_code local_code "
           "home_link wikipedia_link keywords").split()
TOOLS = ["dict", "sqlite", "moonfriction"]
SCRIPT = Path(__file__).resolve()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def prepare(folder, data, sample):
    inputs = []
    for day, commit, full_hash, sample_hash in PINS:
        if sample:
            raw = gzip.decompress((sample / (day + ".csv.gz")).read_bytes())
        else:
            raw = (data / (commit + ".csv")).read_bytes()
        digest = sha256(raw).hexdigest()
        check(digest == (sample_hash if sample else full_hash), f"{day}: SHA-256 mismatch")
        name = day + ".csv"
        (folder / name).write_bytes(raw)
        # These snapshots have one physical line per record, so diff can locate each change.
        check(raw.endswith(b"\n"), f"{day}: incomplete last line")
        regional = io.StringIO(newline="")
        writer = csv.writer(regional, lineterminator="\n")
        writer.writerow(COLUMNS)
        count = small = 0
        seen = set()
        for line, key, cells in records(folder / name):
            count += 1
            check(line == count + 1 and key not in seen, f"{day}: multiline record or duplicate ID")
            seen.add(key)
            small += cells[2] == "small_airport"
            if cells[9] in ("US-AR", "UZ-QR"):
                writer.writerow(cells)
        check(small == (446 if sample else 42810), f"{day}: unexpected small_airport count")
        check(sha256(regional.getvalue().encode()).hexdigest() == sample_hash,
              f"{day}: regional extract differs from pinned sample")
        inputs.append(dict(name=name, commit=commit, sha256=digest, full_sha256=full_hash,
                           regional_sha256=sample_hash,
                           url=f"https://raw.githubusercontent.com/davidmegginson/ourairports-data/{commit}/airports.csv",
                           bytes=len(raw), rows=count, small_airport=small))
    return inputs


def records(path):
    with open(path, encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        check(next(reader) == COLUMNS, "unexpected header")
        for cells in reader:
            check(len(cells) == len(COLUMNS) and cells[0].isdigit(), "invalid CSV row")
            yield reader.line_num, cells[0], cells


def keyed(old, new):
    # Both inputs have already been checked for unique IDs. Keep only one full map.
    left = {key: (line, row) for line, key, row in records(old)}
    old_count, new_count = len(left), 0
    added, changed = [], []
    for line, key, row in records(new):
        new_count += 1
        previous = left.pop(key, None)
        if previous is None:
            added.append((line, row))
        elif previous[1] != row:
            changed.append((*previous, line, row))
    return old_count, new_count, added, list(left.values()), changed


def sql(old, new):
    db = sqlite3.connect(":memory:")
    try:
        for table, path in (("a", old), ("b", new)):
            fields = ", ".join(f"{c} TEXT NOT NULL" for c in COLUMNS[1:])
            db.execute(f"CREATE TABLE {table}(line INTEGER, id TEXT PRIMARY KEY, {fields}) WITHOUT ROWID")
            marks = ",".join("?" for _ in range(len(COLUMNS) + 1))
            db.executemany(f"INSERT INTO {table} VALUES ({marks})",
                           ((line, *row) for line, _, row in records(path)))

        def exclusive(x, y):
            query = f"SELECT {x}.* FROM {x} LEFT JOIN {y} USING(id) WHERE {y}.id IS NULL"
            return [(row[0], row[1:]) for row in db.execute(query)]

        where = " OR ".join(f"a.{c} <> b.{c}" for c in COLUMNS[1:])
        n = len(COLUMNS) + 1
        changed = [(row[0], row[1:n], row[n], row[n+1:]) for row in db.execute(
            f"SELECT a.*, b.* FROM a JOIN b USING(id) WHERE {where}")]
        counts = db.execute("SELECT (SELECT count(*) FROM a), (SELECT count(*) FROM b)").fetchone()
        return *counts, exclusive("b", "a"), exclusive("a", "b"), changed
    finally:
        db.close()


def worker(method, old, new):
    a, b, added, removed, changed = {"dict": keyed, "sqlite": sql}[method](old, new)

    def rows(items):
        return [dict(key=[row[0]], lines=[line, line], values=dict(zip(COLUMNS, row)))
                for line, row in items]

    edits = []
    for i, left, j, right in changed:
        fields = [dict(field=c, before=x, after=y)
                  for c, x, y in zip(COLUMNS, left, right) if x != y]
        edits.append(dict(key=[left[0]], old_lines=[i, i], new_lines=[j, j], fields=fields))
    report = dict(old_rows=a, new_rows=b, added=rows(added), removed=rows(removed), changed=edits,
                  unchanged=a-len(removed)-len(edits), conflicts=[], columns_added=[], columns_removed=[])
    sys.stdout.buffer.write(json.dumps(dict(ok=True, complete=True, report=report),
                                       ensure_ascii=False, separators=(",", ":")).encode())


def reference(folder, left, right, output):
    """Locate hunks by raw physical line, independently of all three ID joins."""
    proc = subprocess.run(["diff", "-U0", left["name"], right["name"]], cwd=folder,
                          stdout=subprocess.PIPE, env=dict(os.environ, LC_ALL="C"))
    check(proc.returncode in (0, 1), "diff failed")
    output.write_bytes(proc.stdout)
    minus, plus = {}, {}
    for line in proc.stdout.decode().split("\n")[2:]:
        if line.startswith("@@"):
            hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
            check(hunk, "unknown unified diff format")
            i, j = map(int, hunk.groups())
        elif line:
            check(line[0] in "+-", "unexpected diff context")
            cells = next(csv.reader([line[1:]], strict=True))
            check(len(cells) == len(COLUMNS), "unexpected diff width")
            side, n = (minus, i) if line[0] == "-" else (plus, j)
            side[cells[0]] = dict(key=cells[:1], lines=[n, n], values=dict(zip(COLUMNS, cells)))
            i += line[0] == "-"
            j += line[0] == "+"
    changes = []
    for key in sorted(minus.keys() & plus.keys()):
        prev, curr = minus.pop(key), plus.pop(key)
        fields = [dict(field=c, before=v, after=curr["values"][c])
                  for c, v in prev["values"].items() if v != curr["values"][c]]
        check(fields, "unexpected reordering or quote-only changes")
        changes.append(dict(key=[key], old_lines=prev["lines"], new_lines=curr["lines"], fields=fields))
    return dict(old_rows=left["rows"], new_rows=right["rows"], added=list(plus.values()),
                removed=list(minus.values()), changed=changes, unchanged=left["rows"]-len(minus)-len(changes),
                conflicts=[], columns_added=[], columns_removed=[])


def events(report):
    """Compare both the complete diff and a consumer rule about small_airport membership."""
    keys, movements = set(), set()
    for kind in ("added", "removed", "changed"):
        report[kind].sort(key=lambda item: item["key"])
        for item in report[kind]:
            key, = item["key"]
            check(key not in keys, f"duplicate event {key}")
            keys.add(key)
            if kind == "changed":
                item["fields"].sort(key=lambda f: f["field"])
                for field in item["fields"]:
                    if field["field"] == "type":
                        if field["before"] == "small_airport":
                            movements.add(("out", key))
                        if field["after"] == "small_airport":
                            movements.add(("in", key))
            elif item["values"]["type"] == "small_airport":
                movements.add(("in" if kind == "added" else "out", key))
    return keys, movements


def measure(cmd, folder, output):
    # On Linux the Python driver's resident set at fork can inflate a small child's
    # wait4 maximum. Start the command from a fresh GNU time process instead.
    peak_file = folder / "peak-kib"
    if sys.platform == "linux":
        cmd = ["/usr/bin/time", "-q", "-f", "%M", "-o", peak_file, "--", *cmd]
    with output.open("xb") as stream:
        start = time.perf_counter_ns()
        with subprocess.Popen(cmd, cwd=folder, stdout=stream) as child:
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
        elapsed = time.perf_counter_ns() - start
    check(child.returncode == 0, f"{output.name}: exit {child.returncode}")
    peak = (int(peak_file.read_text()) / 1024 if sys.platform == "linux"
            else usage.ru_maxrss / 1048576)
    check(peak > 0, f"{output.name}: RSS unavailable")
    raw = output.read_bytes()
    data = json.loads(raw)
    check(data["ok"] is True and data["complete"] is True, f"{output.name}: incomplete")
    return data["report"], dict(file=output.name, sha256=sha256(raw).hexdigest(),
                                wall_ms=elapsed/1e6, peak_rss_mib=peak)


def compare(folder, args, index, left, right):
    pair = f"pair-{index}"
    out = args.output
    expected = reference(folder, left, right, out / f"{pair}.diff")
    keys, movements = events(expected)
    check(movements == (set() if index == 1 else {("out", "16383"), ("in", "613521")}),
          f"{pair}: unexpected small_airport movements")
    summary = dict(old=left["name"], new=right["name"], unchanged=expected["unchanged"],
                   changed_keys=sorted(keys), movements=sorted(movements),
                   keys_in_union=expected["unchanged"] + len(keys),
                   added=len(expected["added"]), removed=len(expected["removed"]),
                   changed=len(expected["changed"]), runs=[], medians={})
    files = [left["name"], right["name"]]
    for r in range(args.rounds):
        shift = r % len(TOOLS)
        for tool in TOOLS[shift:] + TOOLS[:shift]:
            cmd = ([args.cli, "csv", "diff", *files, "--key", "id"] if tool == "moonfriction" else
                   [sys.executable, "-I", SCRIPT, "--worker", tool, *files])
            output = out / f"{pair}-{r+1}-{tool}.json"
            actual, run = measure(cmd, folder, output)
            hits, alerts = events(actual)
            run.update(tool=tool, round=r+1, diff_fp=sorted(hits-keys), diff_fn=sorted(keys-hits),
                       movement_fp=sorted(alerts-movements), movement_fn=sorted(movements-alerts))
            summary["runs"].append(run)
            check(actual == expected, f"{output.name}: wrong counts, lines or values, see {pair}.diff and {run}")
    for tool in TOOLS:
        summary["medians"][tool] = {
            metric: round(median(r[metric] for r in summary["runs"] if r["tool"] == tool), 3)
            for metric in ("wall_ms", "peak_rss_mib")}
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--data", type=Path, help="directory with three <commit>.csv files")
    inputs.add_argument("--sample", type=Path, help="directory with three YYYY-MM-DD.csv.gz files")
    parser.add_argument("--output", type=Path, required=True, help="new directory")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if sys.platform not in ("darwin", "linux") or not hasattr(os, "wait4") or args.rounds < 1:
        parser.error("requires macOS or Linux with wait4, and at least one round")
    args.cli = args.cli.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as root:
        folder = Path(root)
        snapshots = prepare(folder, args.data, args.sample)
        version = subprocess.check_output([args.cli, "--version"], cwd=folder, text=True).strip()
        check(version.startswith("moonfriction "), "expected the native moonfriction CLI")
        report = dict(start_utc=datetime.now(timezone.utc).isoformat(), cli=version,
                      cli_sha256=sha256(args.cli.read_bytes()).hexdigest(),
                      script_sha256=sha256(SCRIPT.read_bytes()).hexdigest(), system=platform.system(),
                      machine=platform.machine(), kernel=platform.release(), python=platform.python_version(),
                      sqlite=sqlite3.sqlite_version, scope="US-AR + UZ-QR" if args.sample else "full",
                      rounds=args.rounds, snapshots=snapshots, pairs=[])
        for i in (1, 2):
            report["pairs"].append(compare(folder, args, i, snapshots[i-1], snapshots[i]))
        for snapshot in snapshots:
            check(sha256((folder / snapshot["name"]).read_bytes()).hexdigest() == snapshot["sha256"],
                  "input modified")
    (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(version, report["scope"], args.rounds, "round(s) matched", args.output / "report.json")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        worker(*sys.argv[2:])
    else:
        main()
