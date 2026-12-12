"""Alternate frozen and candidate reconcile CLIs. Require exact reports before comparing RSS."""
import argparse
import csv
import hashlib
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from benchmark_same_task import ROOT, fixture, oracle, moon_rows, verify

CLI = ROOT / "scripts/cli.mjs"


def sha(file):
    with file.open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
        return h.hexdigest()


def build_info(cli):
    root = cli.parent.parent
    return dict(version=re.search(r'^version = "([^"]+)"', (root / "moon.mod").read_text(), re.M)[1],
                api_sha256=sha(root / "_build/js/release/build/src/api/api.js"), cli_sha256=sha(cli))


def multiline(directory, count):
    # Only the detail cardinality changes. A quoted CRLF belongs to every note.
    master, detail = directory / "catalog.csv", directory / "orders.csv"
    with master.open("w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["id"])
        out.writerows([f"{i:05d}"] for i in range(25000))
    with detail.open("wb") as f:
        f.write(b"key,note\n")
        block = "".join(f'{i:05d},"a\r\nb"\n' for i in range(25000)).encode()
        for _ in range(count // 25000):
            f.write(block)
    with master.open(newline="", encoding="utf-8") as f:
        ids = {r["id"] for r in csv.DictReader(f)}
    with detail.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f, strict=True)
        assert next(reader) == ["key", "note"]
        seen = set()
        for n, (key, value) in enumerate(reader, 1):
            assert key in ids and value == "a\r\nb" and reader.line_num == n * 2 + 1
            seen.add(key)
        assert n == count and seen == ids and len(ids) == 25000


def measure(cli, directory, keys, heap=None):
    command = [str(cli)]
    if cli.suffix == ".mjs":
        command = ["node"] + ([f"--max-old-space-size={heap}"] if heap else []) + command
    command += ["reconcile", "catalog.csv", "orders.csv", *keys]
    with tempfile.TemporaryFile() as stream:
        start = time.perf_counter_ns()
        with subprocess.Popen(command, cwd=directory, stdout=stream) as child:
            _, status, rusage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
        wall_ms = (time.perf_counter_ns() - start) / 1e6
        stream.seek(0)
        payload = stream.read()
    if child.returncode not in (0, 1):
        raise RuntimeError(f"{cli.name}: unexpected exit {child.returncode}")
    rss = rusage.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)
    return (child.returncode, payload), dict(peak_rss_mib=round(rss, 3), wall_ms=round(wall_ms, 3))


def scale(directory, master, count, burst, limit):
    """Read back both files, checking counts and ordered samples independently."""
    parent, child = directory / "catalog.csv", directory / "orders.csv"
    with parent.open("w", encoding="ascii", newline="") as out:
        out.write("id\n")
        out.writelines(f"{i:07d}\n" for i in range(master))
    with child.open("w", encoding="ascii", newline="") as out:
        out.write("key\n")
        out.writelines("unknown\n" if burst and i % 10 else f"{i % master:07d}\n" for i in range(count))
    # Verify the actual dictionary in order before using its interval.
    with parent.open(encoding="ascii", newline="") as src:
        rows = csv.reader(src, strict=True)
        assert next(rows) == ["id"]
        for n, row in enumerate(rows):
            assert row == [f"{n:07d}"]
        assert n + 1 == master
    samples, missing, used = [], 0, bytearray(master)
    with child.open(encoding="ascii", newline="") as src:
        rows = csv.reader(src, strict=True)
        assert next(rows) == ["key"]
        for n, (v,) in enumerate(rows, 1):
            if v.isdigit() and len(v) == 7 and int(v) < master:
                used[int(v)] = 1
            else:
                missing += 1
                if len(samples) < limit:
                    samples.append(dict(key=[v], lines=[n+1, n+1], master_lines=[]))
        assert n == count and missing == (count * 9 // 10 if burst else 0)
    unused = []
    for i, present in enumerate(used):
        if len(unused) == limit:
            break
        if not present:
            unused.append(dict(key=[f"{i:07d}"], lines=[i+2, i+2], master_lines=[]))
    return missing, samples, used.count(0), unused


def exercise(directory, count, shape, tools, rounds, master=25000, limit=5):
    heap = 128 if master >= 250000 else 48
    if shape == "multiline":
        multiline(directory, count)
        keys = ["--key", "id", "key"]
        missing, samples, unused_count, unused = 0, [], 0, []
    elif shape in ("catalog", "burst"):
        keys = ["--key", "id", "key", "--max-examples", str(limit)]
        missing, samples, unused_count, unused = scale(directory, master, count, shape == "burst", limit)
    else:
        fixture(directory, count, 38017, shape == "orphans")
        limit = count
        keys = ["--key", "region", "region", "--key", "sku", "sku", "--max-examples", str(limit)]
        expected = oracle(directory, count)
        missing = len(expected)
        assert missing == (1000 if shape == "orphans" else 0)
    results = []
    reference = None
    for i in range(rounds):
        order = list(tools)
        if i % 2:
            order.reverse()
        for name in order:
            output, data = measure(tools[name], directory, keys)
            if reference is None:
                reference = output
                code, payload = output
                result = json.loads(payload)
                report = result["report"]
                assert code == int(missing > 0) and result["ok"] == (not missing) and result["complete"]
                assert report["matched"] == count - missing and report["detail_rows"] == count
                assert report["master_rows"] == master
                assert all(not report[k]["count"] and not report[k]["examples"]
                           for k in ("duplicate_master", "ambiguous_reference", "empty_master", "empty_reference"))
                if shape in ("clean", "orphans"):
                    verify(name, moon_rows(result, count, code), expected)
                    assert report["unused_master_keys"] == dict(count=0, examples=[])
                else:
                    assert report["missing_reference"] == dict(count=missing, examples=samples)
                    assert report["unused_master_keys"] == dict(count=unused_count, examples=unused)
            if output != reference:
                raise AssertionError(f"{shape} {count}: exit code or output bytes differ")
            results.append(dict(tool=name, **data))
    if measure(tools["candidate"], directory, keys, heap=heap)[0] != reference:
        raise AssertionError("Old-space guard changed output")
    medians = {name: {k: round(statistics.median(x[k] for x in results if x["tool"] == name), 3)
                      for k in ("peak_rss_mib", "wall_ms")} for name in tools}
    return dict(shape=shape, master=master, detail=count, missing=missing, max_examples=limit,
                input_sha256={f.name: sha(f) for f in sorted(directory.glob("*.csv"))},
                stdout_sha256=hashlib.sha256(reference[1]).hexdigest(), exit=reference[0],
                candidate_old_space_mib=heap, medians=medians, samples=results)


SCENARIOS = (
    (100000, "clean", 25000, 100000), (100000, "orphans", 25000, 100000),
    (100000, "multiline", 25000, 5), (1000000, "multiline", 25000, 5),
    (100000, "catalog", 25000, 5), (100000, "catalog", 250000, 5),
    (100000, "catalog", 1000000, 5),
    (1000000, "burst", 25000, 0), (1000000, "burst", 25000, 5),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-cli", type=Path, help="Built scripts/cli.mjs in a 0.38.0 checkout")
    parser.add_argument("--native", type=Path, help="Compare the native JSON executable against the same checkout's Node CLI")
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()
    if args.rounds < 1 or sys.platform not in ("darwin", "linux") or not __debug__:
        parser.error("Requires macOS/Linux, assertions enabled and at least one round")
    tools = {}
    if args.native and args.baseline_cli:
        parser.error("Choose --baseline-cli or --native")
    if args.native:
        native = args.native.resolve()
        if not native.is_file() or native.suffix == ".mjs":
            parser.error("Specify the compiled native executable")
        tools["native"] = native
    if args.baseline_cli:
        tools["baseline"] = args.baseline_cli.resolve()
        if build_info(tools["baseline"])["version"] != "0.38.0":
            parser.error("Expected a 0.38.0 baseline")
    tools["candidate"] = CLI
    def identify():
        return {name: build_info(cli) if name != "native" else
                dict(executable_sha256=sha(cli), version=build_info(CLI)["version"])
                for name, cli in tools.items()}
    builds = identify()
    cases = []
    for count, shape, master, limit in SCENARIOS:
        with tempfile.TemporaryDirectory() as tmp:
            cases.append(exercise(Path(tmp), count, shape, tools, args.rounds, master, limit))
    assert builds == identify()
    print(json.dumps(dict(node=subprocess.check_output(["node", "-v"], text=True).strip(),
                          platform=platform.platform(), python=platform.python_version(),
                          builds=builds, cases=cases), indent=2))


if __name__ == "__main__":
    main()
