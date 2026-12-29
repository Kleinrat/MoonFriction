"""Exercise the unpacked native CLI. Full replay is offline unless --download is given."""
import argparse
from contextlib import closing
import csv
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import tempfile
import time

import consumer_airports as airports
import public_watch as watch
from public_watch import check, sha


def invoke(binary, work, code, *args):
    p = subprocess.run([binary, *args], cwd=work, capture_output=True, timeout=60)
    check(p.returncode == code, (args, code, p.returncode, p.stdout[:300], p.stderr[:300]))
    check(not (p.stdout if code == 2 else p.stderr), f"{args}: unexpected output channel")
    data = json.loads(p.stderr if code == 2 else p.stdout)
    check(data["ok"] is (code == 0) and data["complete"] is (code != 2), f"{args}: wrong status")
    return data, p.stdout


def batches(binary, work):
    args = ("csv", "diff", "old.csv", "new.csv", "--key", "id")
    results = []
    # Cross both the 128-row limit and the threshold for splitting a single
    # duplicate's line spans. One record exceeds 32768 UTF-16 units by itself.
    for n in (127, 128, 129):
        old = [["id", "v"], ["dup", "once"]]
        new = [["id", "v"]]
        added, removed, changed, spans = [], [], [], []
        for i in range(n):
            a, r, k = f"a{i:03}", f"r{i:03}", f"k{i:03}"
            cell = 'a,"雪"\r\n' + "🛩" * (16385 if i == 128 else 1)
            old.extend([[r, "removed"], [k, "before"]])
            new.extend([[a, cell], [k, "after"], ["dup", "again"]])
            x, y = 3 + 2 * i, 2 + 4 * i
            added.append(dict(key=[a], lines=[y, y + 1], values=dict(id=a, v=cell)))
            removed.append(dict(key=[r], lines=[x, x], values=dict(id=r, v="removed")))
            changed.append(dict(key=[k], old_lines=[x + 1, x + 1], new_lines=[y + 2, y + 2],
                                fields=[dict(field="v", before="before", after="after")]))
            spans.append([y + 3, y + 3])
        for name, rows in (("old.csv", old), ("new.csv", new)):
            with (work / name).open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows(rows)
        conflict = dict(key=["dup"], reason="duplicate_key", old_lines=[[2, 2]], new_lines=spans)
        report = dict(old_rows=len(old) - 1, new_rows=len(new) - 1, columns_added=[], columns_removed=[],
                      added=added, removed=removed, changed=changed, unchanged=0, conflicts=[conflict])
        expected = json.dumps(dict(ok=False, complete=True, report=report),
                              separators=(",", ":"), ensure_ascii=False)
        _, wire = invoke(binary, work, 1, *args)
        check(wire == (expected + "\n").encode(), f"{n}: diff bytes, order or line spans changed ({sha(wire)})")
        results.append(dict(rows_per_list=n, duplicate_spans=n + 1, bytes=len(wire), sha256=sha(wire)))
    # A late CSV syntax failure must not leak an earlier partial report.
    with (work / "new.csv").open("ab") as stream:
        stream.write(b'unclosed,"oops')
    failure, _ = invoke(binary, work, 2, *args)
    check(failure["message"] == "new.csv: Unterminated quoted field", failure)
    return dict(batches=results, malformed=failure)


def patterns(binary, work):
    field = dict(name="code", type="string", constraints=dict(pattern="^AB$"))
    resource = dict(name="values", path="values.csv", schema=dict(fields=[field]))
    watch.save(work / "datapackage.json", dict(resources=[resource]))
    results = []
    for value in ("AB", "^AB$"):
        (work / "values.csv").write_bytes(f"code\r\n{value}\r\n".encode())
        for mode in ("", "--strict", "--reference-frictionless"):
            accept = value == ("AB" if mode == "--reference-frictionless" else "^AB$")
            data, _ = invoke(binary, work, int(not accept), "validate", "datapackage.json",
                             *([mode] if mode else []))
            errors = [(e["code"], e["field"], e["row"]) for e in data["errors"]]
            check(errors == ([] if accept else [("pattern", "code", 1)]), data)
            results.append(dict(mode=mode or "default", value=value, accepted=data["ok"]))
    return results


def windows_measure(command, work, output):
    """Use the child handle before closing it. Timing and memory are observations only."""
    import ctypes as c

    class Counters(c.Structure):
        _fields_ = [("cb", c.c_uint32), ("faults", c.c_uint32), ("peak", c.c_size_t),
                    ("remaining", c.c_size_t * 7)]

    counters = Counters()
    counters.cb = c.sizeof(counters)
    query = c.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    query.argtypes = [c.c_void_p, c.POINTER(Counters), c.c_uint32]
    with output.open("xb") as stream:
        start = time.perf_counter_ns()
        with subprocess.Popen(command, cwd=work, stdout=stream) as child:
            check(child.wait() == 0, f"diff failed with exit {child.returncode}")
            elapsed = time.perf_counter_ns() - start
            ok = query(int(child._handle), c.byref(counters), counters.cb)
            error = c.get_last_error() if not ok else None
    raw = output.read_bytes()
    data = json.loads(raw)
    check(data["ok"] is True and data["complete"] is True, f"{output.name}: incomplete")
    stats = dict(file=output.name, sha256=sha(raw), wall_ms=elapsed / 1e6)
    if ok and counters.peak:
        stats["peak_working_set_mib"] = counters.peak / 1048576
    else:
        stats["memory_unavailable"] = "zero peak" if ok else f"WinError {error}"
    return data["report"], stats


def snapshots(binary, work, cache, download):
    sources = watch.prepare(watch.PINNED, work, cache, "pinned", offline=not download)
    files = [work / (source["commit"] + ".csv") for source in sources]
    baseline = watch.ROOT / "docs/benchmarks/consumer-airports-0.45.5"
    measure = windows_measure if platform.system() == "Windows" else airports.measure
    pairs = []
    with closing(sqlite3.connect(":memory:")) as db:
        for i, path in enumerate(files):
            rows, counts = watch.load(db, i, path, watch.PINNED[i])
            check(counts["small_airport"] == 42810, f"{path.name}: unexpected membership")
            sources[i]["rows"] = rows
            if i == 0:
                continue
            command = [binary, "csv", "diff", files[i - 1].name, path.name, "--key", "id"]
            output = work / f"pair-{i}-1-moonfriction.json"
            report, stats = measure(command, work, output)
            watch.verify(report, watch.oracle(db, i - 1, i), sources[i - 1]["rows"], rows)
            # A Windows checkout can convert the stored file's terminating LF to CRLF.
            frozen = (baseline / output.name).read_bytes().replace(b"\r\n", b"\n")
            check(output.read_bytes() == frozen, f"{output.name}: wire differs from 0.45.5 ({stats['sha256']})")
            keys, moves = airports.events(report)
            check(len(keys) == (9 if i == 1 else 17), f"unexpected changes in pair {i}")
            check(moves == (set() if i == 1 else {("out", "16383"), ("in", "613521")}),
                  f"unexpected movements in pair {i}")
            pairs.append(dict(changed_keys=sorted(keys), movements=sorted(moves), **stats))
    for path, source in zip(files, sources):
        check(sha(path.read_bytes()) == source["sha256"], f"{path.name}: input modified")
    distinct = {key for pair in pairs for key in pair["changed_keys"]}
    check(len(distinct) == 26, "expected 26 distinct changed keys")
    return dict(inputs=sources, pairs=pairs, distinct_changed_keys=len(distinct),
                verified="SQLite and native 0.45.5 output bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cache", type=Path, help="three pinned <commit>.csv files")
    mode.add_argument("--synthetic-only", action="store_true")
    parser.add_argument("--download", action="store_true", help="fetch missing files into --cache")
    args = parser.parse_args()
    if args.download and not args.cache:
        parser.error("--download requires --cache")
    binary = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        result = dict(system=platform.system(), machine=platform.machine(), cli_sha256=sha(binary.read_bytes()),
                      cli=subprocess.check_output([binary, "--version"], cwd=work, text=True).strip(),
                      synthetic=batches(binary, work), patterns=patterns(binary, work))
        if args.cache:
            result["airports"] = snapshots(binary, work, args.cache, args.download)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
