"""Compare two release-built csv counts CLIs in alternating, fresh Node processes."""
import argparse
import csv
import hashlib
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from benchmark_external import run_cli_measured
from test_csv_counts import oracle_check
from fetch_transit_replay import MANIFEST, digest

ROOT = Path(__file__).resolve().parents[1]
API = Path("_build/js/release/build/src/api/api.js")


def extract_pair(archives, work):
    catalog = {item["sample_date"]: item for item in json.loads(MANIFEST.read_text())["samples"]}
    files = []
    for date in ("20250110", "20250117"):
        archive = archives / (date + ".zip")
        if digest(archive) != catalog[date]["sha256"]:
            raise ValueError(f"{archive}: archive SHA-256 differs from pinned manifest")
        target = work / (date + ".csv")
        with zipfile.ZipFile(archive) as package:
            if package.namelist().count("stop_times.txt") != 1:
                raise ValueError(f"{archive}: expected one stop_times.txt")
            with package.open("stop_times.txt") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        files.append(target)
    return files



def quoted_control(work):
    """Reproducible quoted fixture: every record is quoted and spans two lines."""
    paths = []
    for tag, rows in (("old", 140000), ("new", 139999)):
        path = work / (tag + "-quoted.csv")
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
            writer.writerow(["trip_id", "notes", "dir", "desc", "stop_no"])
            for i in range(rows):
                writer.writerow([f"T{i // 8:05d}", f'换乘 "{i % 31}"\n继续前行', str(i % 2),
                                 "站点信息,详情", str(i % 32)])
        paths.append(path)
    return paths


def build_identity(cli):
    root = cli.resolve().parents[1]
    version = re.search(r'^version\s*=\s*"([^"]+)"', (root / "moon.mod").read_text(), re.M)[1]
    return {"module_version": version, "cli_sha256": digest(cli), "compiled_api_sha256": digest(root / API)}


def timed(command):
    if hasattr(os, "fork") and hasattr(os, "wait4"):
        return run_cli_measured(command, timeout=1800, poll_interval=0.001)
    start = time.perf_counter()
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=1800)
    return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr,
            "elapsed_ms": (time.perf_counter() - start) * 1000, "peak_rss_mib": None}


def summary(runs, key):
    numbers = [run[key] for run in runs if run[key] is not None]
    if not numbers:
        return None
    return {"min": min(numbers), "median": round(statistics.median(numbers), 2), "max": max(numbers)}


def benchmark(args, files):
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js is required")
    groups = args.group or ["trip_id"]
    limits = ["--min-drop", str(args.min_drop), "--min-drop-percent", str(args.min_drop_percent)]
    options = [token for group in groups for token in ("--group", group)] + limits
    builds = {"baseline": args.baseline.resolve(), "candidate": args.candidate.resolve()}
    pairs = []
    reference_digest = None
    # First warm both the file cache and each CLI once. All measured runs start new processes.
    for index in range(-1, args.pairs):
        order = ["baseline", "candidate"] if index <= 0 or index % 2 == 0 else ["candidate", "baseline"]
        pair = {"order": order}
        for role in order:
            command = [node, str(builds[role]), "csv", "counts", *map(str, files), *options]
            result = timed(command)
            if result["exit_code"] not in (0, 1):
                raise ValueError(f"{role} failed ({result['exit_code']}): {result['stderr'][:1000]}")
            data = json.loads(result["stdout"])
            report = data["report"]
            if not data["complete"] or data["ok"] != (report["alert_count"] == 0) or result["exit_code"] != int(not data["ok"]):
                raise ValueError(f"{role}: inconsistent completion or exit code")
            raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            signature = hashlib.sha256(raw).hexdigest()
            if reference_digest is None:
                reference_digest = signature
            if signature != reference_digest:
                raise ValueError(f"{role}: full JSON differs in pair {index + 1}")
            rss = result["peak_rss_mib"]
            pair[role] = {"elapsed_ms": round(result["elapsed_ms"], 2),
                          "peak_rss_mib": round(rss, 2) if rss is not None else None}
        if index >= 0:
            pairs.append(pair)
    summaries = {}
    for role in builds:
        samples = [pair[role] for pair in pairs]
        summaries[role] = {key: summary(samples, key) for key in ("elapsed_ms", "peak_rss_mib")}
    before = summaries["baseline"]["elapsed_ms"]["median"]
    after = summaries["candidate"]["elapsed_ms"]["median"]
    machine = json.loads(subprocess.check_output(
        [node, "-p", "JSON.stringify({node:process.version, cpu:require('node:os').cpus()[0]?.model || null})"],
        text=True))
    output = {"environment": {**machine, "os": platform.system(), "os_release": platform.release(), "arch": platform.machine()},
              "builds": {role: build_identity(cli) for role, cli in builds.items()},
              "inputs": [{"name": path.name, "bytes": path.stat().st_size, "sha256": digest(path)} for path in files],
              "groups": groups, "min_drop": args.min_drop, "min_drop_percent": args.min_drop_percent,
              "method": "One untimed warm-up per CLI, fresh serial processes in alternating pair order, warm file cache. "
                        "Wall time includes process startup, CSV reads, counting, comparison and JSON write. "
                        "POSIX wait4 samples completion at 1ms intervals; RSS is per child.",
              "pairs": pairs, "summary": summaries, "median_speedup": round(before / after, 3),
              "median_time_reduction_percent": round(100 * (1 - after / before), 2),
              "result": {"canonical_json_sha256": reference_digest, "exit_code": result["exit_code"],
                         "old_rows": report["old_rows"], "new_rows": report["new_rows"],
                         "changed_groups": len(report["changes"]), "alert_count": report["alert_count"]}}
    if args.quoted_control and len(groups) == 1:
        # Independently parse both files with Python csv, then count and compare in SQLite.
        checked = oracle_check(builds["candidate"], *files, min_drop=args.min_drop,
                               percent=args.min_drop_percent, group=groups[0])
        if checked != report:
            raise ValueError("SQLite cross-check differs from the timed report")
        output["sqlite_cross_check"] = {"old_groups": checked["old_groups"],
                                        "new_groups": checked["new_groups"],
                                        "unchanged_groups": checked["unchanged_groups"],
                                        "changes": checked["changes"]}
    if args.profile:
        output["single_pass_profile_ms"] = {
            role: json.loads(subprocess.check_output(
                [node, str(ROOT / "scripts/profile_csv_counts.mjs"), str(cli), *map(str, files),
                 json.dumps(groups), str(args.min_drop), str(args.min_drop_percent)], text=True))
            for role, cli in builds.items()}
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="previous release's scripts/cli.mjs")
    parser.add_argument("--candidate", type=Path, default=ROOT / "scripts/cli.mjs")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--files", nargs=2, type=Path, metavar=("OLD", "NEW"))
    inputs.add_argument("--quoted-control", action="store_true",
                        help="generate an all-quoted multiline UTF-8 control before timing")
    inputs.add_argument("--archives", type=Path, default=ROOT / "work/transit-replay",
                        help="directory with the two pinned MBTA ZIPs, extracted before timing")
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--group", action="append", help="repeat for a composite key (default trip_id)")
    parser.add_argument("--min-drop", type=int, default=2)
    parser.add_argument("--min-drop-percent", type=int, default=20)
    parser.add_argument("--profile", action="store_true", help="also profile one 64 KiB scan per build after timing")
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be positive")
    with tempfile.TemporaryDirectory() as temp:
        files = args.files
        if args.quoted_control:
            files = quoted_control(Path(temp))
        elif files is None:
            files = extract_pair(args.archives, Path(temp))
        print(json.dumps(benchmark(args, files), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
