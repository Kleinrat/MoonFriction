"""Reproduce a simulated size-only handoff on immutable, real OurAirports CSVs."""
import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

import holdout
from public_watch import ROOT, check, oracle, sha, verify

TABLES = ("airports", "runways")
SAMPLE = holdout.HERE / "delivery"
EXTRACTS = "a81820fa41c5fefd98df211fd2811ecf906072bf33180dd9f36aaa40d0bf178f"


def receipt(digests, revision):
    """Derive the only possible two-leaf tree here independently of both clients."""
    leaves = [sha(f"mfd1/leaf/{digests[t]}/{t}.csv".encode()) for t in TABLES]
    root = sha(("mfd1/node/1/0/" + "".join(leaves)).encode())
    return root, sha(f"mfd1/receipt/2/{revision}/{root}".encode())


def load(db, files):
    header, counts = None, []
    for i, path in enumerate(files):
        db.execute(f"CREATE TABLE t{i}(id TEXT PRIMARY KEY, first INT, last INT, cells TEXT)")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            fields = next(reader, [])
            check(fields and fields[0] == "id" and len(set(fields)) == len(fields), "bad header")
            check(header is None or header == fields, "schema changed")
            header = fields

            def records():
                start = reader.line_num + 1
                for row in reader:
                    check(len(row) == len(fields) and row[0], f"malformed {path.name}:{start}")
                    yield row[0], start, reader.line_num, json.dumps(row, ensure_ascii=False)
                    start = reader.line_num + 1

            db.executemany(f"INSERT INTO t{i} VALUES (?,?,?,?)", records())
        counts.append(db.execute(f"SELECT count(*) FROM t{i}").fetchone()[0])
    return oracle(db, 0, 1, header), counts


def extracts(meta):
    pairs = []
    for period in ("before", "after"):
        paths = {t: SAMPLE / f"{period}-{t}.csv" for t in TABLES}
        for path in paths.values():
            check(sha(path.read_bytes()) == meta[path.name], "bad extract " + path.name)
        pairs.append(paths)
    return pairs


def verify_extracts(meta, pairs, raw):
    """Prove the small example contains exactly the changed physical records of this pair."""
    for table in TABLES:
        before, after = (version[table].read_bytes().split(b"\n") for version in raw)
        check(len(before) == len(after) and before[0] == after[0], "unexpected layout")
        lines = [i for i, (a, b) in enumerate(zip(before, after), 1) if a != b]
        check(lines == meta[table + "_lines"], "incomplete extraction")
        for data, pair in zip((before, after), pairs):
            sample = b"\n".join([data[0], *(data[i-1] for i in lines), b""])
            check(sample == pair[table].read_bytes(), "extract differs from source")


def run_pair(work, binary, before, after, first, last, detail):
    def invoke(kind, *args, code=0):
        if binary:
            host = [binary, kind]
        elif kind == "csv":
            host = ["node", ROOT / "scripts/cli.mjs", "csv"]
        else:
            host = ["node", ROOT / "scripts/shard-integrity.mjs"]
        proc = subprocess.run([*host, *args], cwd=work, capture_output=True, timeout=120)
        check(proc.returncode == code, f"{kind} {args[0]} exited {proc.returncode}: " +
              (proc.stderr or proc.stdout)[:400].decode("utf-8", "replace"))
        report = json.loads(proc.stdout)
        check(report["ok"] is (code == 0), "result conflicts with exit code")
        return report

    pins = dict(first)
    revision = 1

    def confirm(report, scope, paths):
        root, token = receipt(pins, revision)
        check((report["root"], report["receipt"]) == (root, token), "wrong root or receipt")
        check(report["coverage"] == scope and report["count"] == 2, "incorrect scope")
        check(report["checkedFiles"] == len(paths) and
              report["checkedBytes"] == sum(p.stat().st_size for p in paths), "incorrect read counts")
        return token

    folder = work / "data"
    folder.mkdir()
    store = "base.json" if binary else "tree.db"
    for t in TABLES:
        shutil.copyfile(before[t], folder / (t + ".csv"))
    token = confirm(invoke("shards", "build", folder, store), "full", list(before.values()))
    for t in TABLES:
        shutil.copyfile(after[t], folder / (t + ".csv"))
    # Both files arrive. Simulate a sender deciding what to report solely by byte count.
    selected = [t for t in TABLES if before[t].stat().st_size != after[t].stat().st_size]
    changed = [t for t in TABLES if first[t] != last[t]]
    missing = [t for t in changed if t not in selected]
    checks = []
    for subset, omitted in ((selected, missing), (missing, [])):
        if subset:
            advice = {"base": token, "files": [[t + ".csv", last[t]] for t in subset]}
            (work / "changes.json").write_text(json.dumps(advice), encoding="utf-8")
            revision += 1
            target = f"state{revision}.json" if binary else store
            extra = ["--out", target] if binary else []
            partial = invoke("shards", "update", folder, store, "--trusted-changes", "changes.json", *extra)
            store = target
            pins.update({t: last[t] for t in subset})
            token = confirm(partial, "selected", [after[t] for t in subset])
            check(partial["changedFiles"] == len(subset), "wrong update count")
        full = invoke("shards", "verify", folder, store, "--expect", token, code=int(bool(omitted)))
        confirm(full, "full", list(after.values()))
        check(full.get("mismatches", []) == [{"path": t+".csv", "reason": "checksum"} for t in omitted]
              and full.get("errors", 0) == len(omitted), "wrong omissions")
        checks.append(dict(reported=subset, full_ok=full["ok"], mismatches=full.get("mismatches", [])))
        if not omitted:
            break
    check(token == receipt(last, revision)[1], "repair incomplete")
    report = invoke("csv", "diff", before["runways"], after["runways"], "--key", "id")
    check(report["complete"] is True, "incomplete diff")
    with closing(sqlite3.connect(work / "oracle.sqlite")) as db:
        expected, counts = load(db, [before["runways"], after["runways"]])
    verify(report["report"], expected, *counts)
    changes = expected["changed"]
    summary = dict(changed=changed, missed_by_size=missing, checks=checks, final_receipt=token,
                   runway_bytes=[p["runways"].stat().st_size for p in (before, after)],
                   runway_rows=counts, added=len(expected["added"]), removed=len(expected["removed"]),
                   modified=len(changes), cells=sum(len(row["fields"]) for row in changes))
    if detail:
        summary["records"] = changes
    return summary


def replay(cache, download, binary):
    sources = holdout.locked((holdout.HERE / "sources.json").read_bytes(), holdout.SOURCES)
    meta = holdout.locked((SAMPLE / "extracts.json").read_bytes(), EXTRACTS)
    sample = extracts(meta)
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
        files = [{t: holdout.raw(cache, download, pin, t).resolve() for t in TABLES} for pin in sources]
        verify_extracts(meta, sample, files[:2])
        pins = sources
    else:
        files = sample
        pins = [{t: meta[p[t].name] for t in TABLES} for p in sample]
    windows = []
    for i, (before, after) in enumerate(zip(files, files[1:])):
        with TemporaryDirectory(prefix="mf-delivery-") as tmp:
            result = run_pair(Path(tmp), binary, before, after, pins[i], pins[i+1], i == 0)
        result["commits"] = [s["commit"] for s in sources[i:i+2]]
        windows.append(result)
    example = windows[0]
    check(example["missed_by_size"] == ["runways"] and example["modified"] == 7
          and example["cells"] == 21 and not example["added"] and not example["removed"],
          "unexpected first window")
    for row in example["records"]:
        for period in ("old_lines", "new_lines"):
            start, end = row[period]
            check(start == end, "unexpected wrapped source record")
            line = start if cache else meta["runways_lines"][start - 2]
            check(line in meta["runways_lines"], "unknown physical line")
            row["source_" + period] = [line, line]
    return dict(data="full" if cache else "extract", scenario="simulated size-only manifest",
                compared_files=2*len(windows), changed_files=sum(len(w["changed"]) for w in windows),
                missed_files=sum(len(w["missed_by_size"]) for w in windows), windows=windows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, help="verify all pinned files from this cache")
    parser.add_argument("--download", action="store_true", help="retrieve missing files into --cache")
    parser.add_argument("--native", type=Path, help="standalone executable (default: built JS CLI)")
    args = parser.parse_args()
    if args.download and not args.cache:
        parser.error("--download requires --cache")
    try:
        result = replay(args.cache, args.download, args.native.resolve() if args.native else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, csv.Error, sqlite3.Error, subprocess.SubprocessError) as error:
        parser.exit(1, f"delivery replay failed: {error}\n")
