"""Measure external diagnosis on deterministic, sparse-anomaly CSV snapshots.

Examples:
  python3 scripts/benchmark_diagnose_external.py --sizes 1000000
  python3 scripts/benchmark_diagnose_external.py --sizes 1000000 5000000 10000000
Use --cli for an offline pack, and --work-dir for a disk with sufficient space.
Requires Python 3.9+; peak RSS measurements use POSIX wait4 on macOS/Linux.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from test_diagnose_external import arguments, assert_report, oracle

ROOT = Path(__file__).resolve().parents[1]
KEYS = ("tenant", "id")
GROUPS = ("store", "sku")


def fixture(work, n):
    """Emit n rows per side; reverse order to prevent positional alignment.

    Anomalies: disappearance, count decrease, equal-count replacement, an
    ordinary move, and an addition. Numeric-looking identities are treated as
    text. Group cardinality stays bounded so the output is small. The SQL
    reference independently reads the on-disk CSV, rather than sharing the
    generator's mutation logic or receiving a list of expected keys.
    """
    files = [work / "before.csv", work / "after.csv"]
    columns = [*KEYS, *GROUPS]
    # id 0 belongs to a singleton group that disappears; id 1 stays missing
    # from a regular group; id 2 is replaced by a different identity.
    for side, path in enumerate(files):
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(columns)
            indexes = range(n) if not side else reversed(range(n))
            for i in indexes:
                group = ("vanished", "00") if i == 0 else (f"store{i % 16:02}", f"{(i // 16) % 8:02}")
                if side and i in (0, 1):
                    continue
                if side and i == 3:
                    group = ("moved", "00")
                key = f"{i:012}"
                if side and i == 2:
                    key = "replacement"
                writer.writerow((f"tenant{i % 5}", key, *group))
            if side:
                writer.writerow(("tenantX", "added-1", "new", "00"))
                writer.writerow(("tenantX", "added-2", "new", "00"))
    return files


def measured(command, timeout):
    if not hasattr(os, "wait4") or not hasattr(os, "fork"):
        raise RuntimeError("Per-child peak RSS requires POSIX wait4 (macOS or Linux)")
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        started = time.perf_counter()
        pid = os.fork()
        if pid == 0:
            try:
                os.dup2(out.fileno(), 1)
                os.dup2(err.fileno(), 2)
                os.execvp(command[0], command)
            except BaseException:
                os._exit(127)
        deadline = time.monotonic() + timeout
        try:
            while True:
                done, status, usage = os.wait4(pid, os.WNOHANG)
                if done == pid:
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError(f"diagnosis exceeded {timeout}s")
                time.sleep(0.02)
        except BaseException:
            os.kill(pid, signal.SIGKILL)
            os.wait4(pid, 0)
            raise
        wall = time.perf_counter() - started
        rss_mib = usage.ru_maxrss / (1024**2 if sys.platform == "darwin" else 1024)
        out.seek(0)
        err.seek(0)
        return {"exit_code": os.waitstatus_to_exitcode(status), "wall_seconds": round(wall, 3),
                "peak_rss_mib": round(rss_mib, 3), "stdout": out.read().decode("utf-8"),
                "stderr": err.read().decode("utf-8")}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def benchmark(args, n, work):
    generation_started = time.perf_counter()
    files = fixture(work, n)
    generation_seconds = round(time.perf_counter() - generation_started, 3)
    temp = work / "diagnose-temp"
    temp.mkdir()
    cache = None
    if args.cache:
        cache = work / "diagnose-cache"
        cache.mkdir()

    # Measure a fresh Node process before the SQLite scan. Generation will
    # often leave the OS file cache warm; do not claim cold physical I/O.
    command = arguments(args.cli.resolve(), files, KEYS, GROUPS, memory=args.memory_mib,
                        temp=temp, cache=cache, heap_mib=args.heap_mib)
    observations = [measured(command, args.timeout)]
    if args.cache:
        observations.append(measured(command, args.timeout))
    for record in observations:
        assert record["exit_code"] == 1, (record["exit_code"], record["stderr"][:1500], record["stdout"][-1500:])
    # Independently read CSV bytes and create on-disk PK-indexed SQLite tables,
    # anti-join and aggregate. No quadratic cross products or N-row Python set.
    oracle_started = time.perf_counter()
    db_path = work / "oracle.db"
    expected = oracle(files, KEYS, GROUPS, db_file=str(db_path), unique=True)
    oracle_seconds = round(time.perf_counter() - oracle_started, 3)
    results = []
    for index, record in enumerate(observations):
        summary = assert_report(record.pop("stdout"), record.pop("stderr"), record["exit_code"], expected,
                                cache_hits=(2*index if args.cache else None))
        results.append({"run": "cache-reuse" if index else "first-run", **record, "summary": summary})
    # n records on each side, but not the same set of identities.
    events, _, summary = expected
    assert summary["old_rows"] == summary["new_rows"] == n
    assert summary["missing"] == summary["added"] == 3 and summary["moved"] == 1
    assert {e["reason"] for e in events if e["type"] == "missing"} == {
        "group_disappeared", "group_decreased", "count_offset"}
    assert not any(temp.iterdir()), "temporary runs left after diagnosis"
    return {
        "rows_per_snapshot": n, "total_rows": 2*n,
        "key_columns": KEYS, "group_columns": GROUPS,
        "memory_mib": args.memory_mib, "node_heap_limit_mib": args.heap_mib,
        "files": [{"name": p.name, "bytes": p.stat().st_size, "sha256": sha256(p)} for p in files],
        "generation_seconds": generation_seconds, "sqlite_oracle_seconds": oracle_seconds,
        "sqlite_oracle_bytes": db_path.stat().st_size,
        "sqlite_cross_check": {"passed": True, **summary},
        "observations": results,
        "persistent_cache_bytes": (sum(p.stat().st_size for p in cache.rglob("*") if p.is_file())
                                   if cache is not None else None),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000000])
    parser.add_argument("--memory-mib", type=int, default=4)
    parser.add_argument("--heap-mib", type=int, default=256)
    parser.add_argument("--timeout", type=int, default=3600, help="per CLI run in seconds")
    parser.add_argument("--work-dir", type=Path, help="parent directory for temporary fixtures and oracle")
    parser.add_argument("--cache", action="store_true", help="also measure reuse of a persistent cache")
    args = parser.parse_args()
    if any(size < 256 for size in args.sizes):
        parser.error("each size must be at least 256 rows to exercise partial group decreases")
    if args.memory_mib < 1 or args.heap_mib < 1 or args.timeout < 1:
        parser.error("memory, heap size and timeout must be positive")
    if not shutil.which("node"):
        parser.error("Node.js is required")
    if args.work_dir and not args.work_dir.is_dir():
        parser.error("--work-dir must designate an existing directory")
    environment = {
        "os": platform.system(), "release": platform.release(), "architecture": platform.machine(),
        "python": platform.python_version(),
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
        "cli_sha256": sha256(args.cli),
        "method": "Fresh Node process per run, wall time includes CLI startup, all CSV reads, external processing and JSONL output; wait4 peak child RSS; CLI peak temporary disk from summary. OS cache is not flushed. SQLite oracle uses independent Python csv and indexed joins.",
    }
    # Emit one JSONL object per completed size. This preserves smaller-size
    # evidence even if a later multi-million row run fails or times out.
    print(json.dumps({"environment": environment}), flush=True)
    for n in args.sizes:
        with tempfile.TemporaryDirectory(prefix=f"moonfriction-diagnose-{n}-", dir=args.work_dir) as directory:
            result = benchmark(args, n, Path(directory))
            print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
