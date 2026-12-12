"""A/B external validation on identical files, with SQLite read-back for every run."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile

from benchmark_external import generate_fixture, run_cli_measured, verify_cli
from benchmark_lookup_memory import CLI, build_info, sha
from test_external_transit import replay_archive


def identify(cli):
    return dict(**build_info(cli), spill_sha256=sha(cli.with_name("spill.mjs")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-cli", type=Path, help="Built 0.41.0 scripts/cli.mjs")
    parser.add_argument("--mbta", type=Path, help="Fixed 20250131.zip archive")
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--rows", type=int, default=1000000)
    parser.add_argument("--budgets", type=int, nargs="+", default=[4, 16])
    parser.add_argument("--semi-space", action="store_true",
                        help="Repeat both builds under a smaller V8 nursery, reported separately")
    args = parser.parse_args()
    node = shutil.which("node")
    if not __debug__ or not hasattr(os, "wait4") or not node:
        parser.error("Use Python with assertions and wait4, and Node on PATH")
    if (args.rounds < 1 or args.rows < 1000 or any(not 1 <= b <= 256 for b in args.budgets)):
        parser.error("Need positive rounds, >=1000 products and budgets in 1..256")
    tools = {}
    if args.baseline_cli:
        tools["baseline"] = args.baseline_cli.resolve()
        if identify(tools["baseline"])["version"] != "0.41.0":
            parser.error("Expected 0.41.0 baseline")
    tools["candidate"] = CLI
    builds = {name: identify(cli) for name, cli in tools.items()}
    cases = []

    def compare(manifest, expected, name, budget):
        sources = [manifest] + [manifest.parent / r["path"]
                                for r in json.loads(manifest.read_bytes())["resources"]]
        before = {p.name: sha(p) for p in sources}
        outputs = []
        digest = None
        for flags in ([[], ["--max-semi-space-size=2"]] if args.semi_space else [[]]):
            samples = []
            for i in range(args.rounds):
                for label in list(tools)[::(-1 if i % 2 else 1)]:
                    command = [node, *flags, str(tools[label]), "validate-external", str(manifest),
                               "--memory-mib", str(budget), "--max-errors", str(len(expected)+1)]
                    result = run_cli_measured(command, 600)
                    report, stats = verify_cli(result, expected)
                    actual = hashlib.sha256(result["stdout"].encode()).hexdigest()
                    if digest is None:
                        digest = actual
                    assert actual == digest, "output order, contents or spill counters changed"
                    samples.append(dict(tool=label, elapsed_ms=round(result["elapsed_ms"], 3),
                                        peak_rss_mib=round(result["peak_rss_mib"], 3)))
            medians = {tool: {key: round(statistics.median(
                s[key] for s in samples if s["tool"] == tool), 3)
                for key in ("peak_rss_mib", "elapsed_ms")} for tool in tools}
            outputs.append(dict(node_flags=flags, samples=samples, medians=medians))
            print(name, budget, flags, medians, file=sys.stderr, flush=True)
        assert before == {p.name: sha(p) for p in sources}
        cases.append(dict(name=name, memory_mib=budget, input_sha256=before, stdout_sha256=digest,
                          diagnostics_verified=len(expected), resources=report["resources"],
                          stats=stats, runs=outputs))
        return report

    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp) / "data"
        expected = generate_fixture(package, Path(tmp) / "oracle.sqlite", args.rows)
        for budget in args.budgets:
            compare(package / "datapackage.json", expected, "synthetic", budget)

    def transit(manifest, positions):
        expected = {("foreign-key", "stop_times", field, row, "stop_times.txt", line, line)
                    for row, line, field in positions}
        name = "mbta-injected" if positions else "mbta-original"
        return compare(manifest, expected, name, args.budgets[0])

    archive = replay_archive(args.mbta, transit) if args.mbta else None
    assert builds == {name: identify(cli) for name, cli in tools.items()}
    print(json.dumps(dict(platform=platform.platform(), node=subprocess.check_output(
        [node, "--version"], text=True).strip(), python=platform.python_version(),
        sqlite=sqlite3.sqlite_version, rounds=args.rounds, builds=builds,
        archive=archive, cases=cases), indent=2))


if __name__ == "__main__":
    main()
