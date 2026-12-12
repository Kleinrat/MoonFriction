"""Measure streamed CSV/SARIF reports in fresh processes and check every result."""
import argparse
import csv
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

from benchmark_lookup_memory import CLI, build_info, sha


def prepare(folder, rows, burst):
    parent = folder / "catalog.csv"
    child = folder / "orders.csv"
    parent.write_bytes(b"id\n001\n")
    # Every record spans two physical lines. Include a quoted comma.
    with child.open("wb") as output:
        output.write(b"sku,note\r\n")
        group = b'001,"x,\r\ny"\n' + (b'002,"x,\r\ny"\n' if burst else b'001,"x,\r\ny"\n') * 9
        assert rows % 10 == 0
        for _ in range(rows // 10):
            output.write(group)
    expected = []
    with child.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        for i, row in enumerate(reader, 1):
            assert row["note"] == "x,\r\ny" and reader.line_num == 2 * i + 1
            if row["sku"] != "001":
                assert row["sku"] == "002"
                expected.append(reader.line_num)
        assert i == rows
    assert len(expected) == (rows * 9 // 10 if burst else 0)
    return expected, [sha(parent), sha(child)]


def verify(file, fmt, expected):
    with file.open(encoding="utf-8-sig", newline="") as stream:
        if fmt == "csv":
            reader = csv.reader(stream, strict=True)
            assert len(next(reader)) == 7
            for line in expected:
                row = next(reader)
                assert row == ["明细找不到编号", "明细", str(line - 1), str(line), '["002"]', "", "严格匹配"]
            assert next(reader, None) is None
        else:
            run, = json.load(stream)["runs"]
            assert len(run["results"]) == len(expected)
            for hit, line in zip(run["results"], expected):
                assert hit["ruleId"] == "reconcile.missing_reference"
                source = hit["locations"][0]["physicalLocation"]
                assert source["artifactLocation"]["uri"] == "orders.csv"
                assert source["region"] == {"startLine": line - 1, "endLine": line}


def measure(cli, directory, fmt, expected, guard=False):
    target = directory / "result"
    host = ["node"] + (["--max-old-space-size=48"] if guard else [])
    scratch = directory / "temp"
    scratch.mkdir(exist_ok=True)
    command = host + [str(cli), "reconcile", "catalog.csv", "orders.csv", "--key", "id", "sku",
                      "--format", fmt, "--max-examples", "0"]
    with target.open("wb") as output:
        start = time.perf_counter_ns()
        with subprocess.Popen(command, env=dict(os.environ, TMPDIR=str(scratch)),
                              cwd=directory, stdout=output) as child:
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
        elapsed = time.perf_counter_ns() - start
    assert child.returncode == int(bool(expected)), child.returncode
    assert not list(scratch.iterdir()), "temporary output survived"
    # Only the CLI process is timed. The independent reader runs afterwards.
    verify(target, fmt, expected)
    total = usage.ru_maxrss / (1048576 if sys.platform == "darwin" else 1024)
    return (target.stat().st_size, sha(target)), dict(peak_rss_mib=round(total, 3), wall_ms=round(elapsed / 1e6, 3))


def run(tools, root, rows, burst, rounds, fmt):
    expected, inputs = prepare(root, rows, burst)
    reference, samples = None, []
    for i in range(rounds):
        for name in list(tools)[::(-1 if i % 2 else 1)]:
            signature, stats = measure(tools[name], root, fmt, expected)
            if reference is None:
                reference = signature
            assert signature == reference
            samples.append(dict(tool=name, **stats))
    assert measure(tools["candidate"], root, fmt, expected, guard=True)[0] == reference
    summary = {name: {field: round(statistics.median(s[field] for s in samples if s["tool"] == name), 3)
                      for field in ("peak_rss_mib", "wall_ms")} for name in tools}
    return dict(format=fmt, detail_rows=rows, missing=len(expected), input_sha256=inputs,
                output_bytes=reference[0], stdout_sha256=reference[1], candidate_old_space_mib=48,
                medians=summary, samples=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-cli", type=Path, help="Built v0.40.0 scripts/cli.mjs")
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    if sys.platform not in ("linux", "darwin") or args.rounds < 1 or not __debug__:
        parser.error("Use macOS/Linux, assertions enabled and positive rounds")
    tools = {}
    if args.baseline_cli:
        tools["baseline"] = args.baseline_cli.resolve()
        if build_info(tools["baseline"])["version"] != "0.40.0":
            parser.error("Expected v0.40.0")
    tools["candidate"] = CLI
    builds = {name: build_info(cli) for name, cli in tools.items()}
    cases = []
    for rows, burst in [(10000 if args.quick else 1000000, False),
                        (10000 if args.quick else 100000, True)]:
        for fmt in ("csv", "sarif"):
            with tempfile.TemporaryDirectory() as temp:
                cases.append(run(tools, Path(temp), rows, burst, args.rounds, fmt))
    assert builds == {name: build_info(cli) for name, cli in tools.items()}
    print(json.dumps(dict(builds=builds, node=subprocess.check_output(["node", "-v"], text=True).strip(),
                          platform=platform.platform(), python=platform.python_version(), cases=cases), indent=2))


if __name__ == "__main__":
    main()
