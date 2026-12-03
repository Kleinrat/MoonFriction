"""Compare external CSV package validation with a SQLite anti-join and measure child RSS."""
import argparse
import csv
import json
import os
import platform
import shutil
import signal
import sqlite3
import subprocess
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "cli.mjs"
BASE_SKU = 2 ** 53
CHUNK = 10_000


def _flush(db, statement, rows):
    if rows:
        db.executemany(statement, rows)
        rows.clear()


def generate_fixture(package: Path, oracle_path: Path, count: int):
    """Stream the package and SQLite oracle; return the expected diagnostic set."""
    package.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(oracle_path))
    try:
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        db.execute("PRAGMA temp_store=FILE")
        db.execute("CREATE TABLE catalog(region TEXT, sku INTEGER, PRIMARY KEY(region, sku))")

        products = package / "products.csv"
        with products.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["region", "sku"])
            rows = []
            for i in range(count):
                region = f"r{i % 17:02d}"
                sku = BASE_SKU + i
                writer.writerow([region, str(sku)])
                rows.append((region, sku))
                if len(rows) >= CHUNK:
                    _flush(db, "INSERT INTO catalog VALUES (?, ?)", rows)
            _flush(db, "INSERT INTO catalog VALUES (?, ?)", rows)
        db.commit()

        source_specs = [
            ("orders", 1, 0),
            ("shipments", 3, 1),
        ]
        for table, stride, offset in source_specs:
            db.execute(
                f"CREATE TABLE {table}(row INTEGER PRIMARY KEY, region TEXT, sku INTEGER)"
            )
            path = package / (table + ".csv")
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(["region", "sku"])
                rows = []
                for i in range(count):
                    index = (i * stride + offset) % count
                    region = f"r{index % 17:02d}"
                    sku = BASE_SKU + index
                    csv_region = region
                    csv_sku = str(sku)
                    db_region = region
                    db_sku = sku
                    mode = i % 1000
                    if mode == 0:
                        # Entirely unknown region; the pair must not resolve.
                        csv_region = "unknown"
                        db_region = "unknown"
                    elif mode == 1:
                        # Both components exist separately, but not as a pair.
                        csv_region = f"r{(index % 17 + 1) % 17:02d}"
                        db_region = csv_region
                    elif mode == 2:
                        # Same region, wrong SKU.
                        db_sku = sku + 1
                        csv_sku = str(db_sku)
                    elif mode == 3:
                        # Missing source component: current policy skips it.
                        csv_region = ""
                        db_region = None
                    elif mode == 4:
                        # Missing source component: current policy skips it.
                        csv_sku = ""
                        db_sku = None
                    elif mode == 7:
                        # Logical integer remains equal to the catalog value.
                        csv_sku = "00" + str(sku)
                    writer.writerow([csv_region, csv_sku])
                    rows.append((i + 1, db_region, db_sku))
                    if len(rows) >= CHUNK:
                        _flush(
                            db,
                            f"INSERT INTO {table} VALUES (?, ?, ?)",
                            rows,
                        )
                _flush(db, f"INSERT INTO {table} VALUES (?, ?, ?)", rows)
            db.commit()

        # SQLite is the independent oracle; no Python set of all rows is built.
        expected = set()
        for table in ("orders", "shipments"):
            cursor = db.execute(
                f"""
                SELECT o.row
                FROM {table} o
                WHERE o.region IS NOT NULL
                  AND o.sku IS NOT NULL
                  AND NOT EXISTS (
                    SELECT 1 FROM catalog c
                    WHERE c.region = o.region AND c.sku = o.sku
                  )
                ORDER BY o.row
                """
            )
            for (row,) in cursor:
                expected.add(
                    (
                        "foreign-key",
                        table,
                        "region, sku",
                        row,
                        table + ".csv",
                        row + 1,
                        row + 1,
                    )
                )
        fields = [{"name": "region", "type": "string"}, {"name": "sku", "type": "integer"}]
        keys = ["region", "sku"]
        resources = []
        for table in ("products", "orders", "shipments"):
            schema = {"fields": fields}
            if table == "products":
                schema["primaryKey"] = keys
            else:
                schema["foreignKeys"] = [{"fields": keys, "reference": {"resource": "products", "fields": keys}}]
            resources.append({"name": table, "path": table + ".csv", "schema": schema})
        manifest = {"resources": resources}
        (package / "datapackage.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        return expected
    finally:
        db.close()


def run_cli_measured(command, timeout, *, poll_interval=0.02):
    """Run the CLI once and return output, exit status, elapsed ms and peak RSS."""
    if not hasattr(os, "fork") or not hasattr(os, "wait4"):
        raise RuntimeError("Peak RSS measurement requires POSIX fork/wait4 (macOS/Linux)")
    node = command[0]
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        started = time.perf_counter()
        pid = os.fork()
        if pid == 0:
            try:
                os.dup2(out.fileno(), sys.stdout.fileno())
                os.dup2(err.fileno(), sys.stderr.fileno())
                os.execv(node, command)
            except BaseException:
                os._exit(127)
        deadline = time.monotonic() + timeout
        while True:
            done, status, usage = os.wait4(pid, os.WNOHANG)
            if done == pid:
                break
            if time.monotonic() > deadline:
                os.kill(pid, signal.SIGKILL)
                os.wait4(pid, 0)
                raise RuntimeError("CLI exceeded timeout of %d seconds" % timeout)
            time.sleep(poll_interval)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode("utf-8", "replace")
        stderr = err.read().decode("utf-8", "replace")
    if os.WIFEXITED(status):
        exit_code = os.WEXITSTATUS(status)
    elif os.WIFSIGNALED(status):
        exit_code = -os.WTERMSIG(status)
    else:
        exit_code = -999
    rss = usage.ru_maxrss
    rss_bytes = rss if sys.platform == "darwin" else rss * 1024
    return {
        "exit_code": exit_code,
        "elapsed_ms": elapsed_ms,
        "peak_rss_mib": rss_bytes / (1024.0 * 1024.0),
        "stdout": stdout,
        "stderr": stderr,
        "command": command,
    }


def normalize_error(error):
    source = error.get("source") if isinstance(error, dict) else None
    if not isinstance(source, dict):
        raise ValueError("diagnostic has no source object: %r" % (error,))
    path = source.get("path")
    return (
        error.get("code"),
        error.get("resource"),
        error.get("field"),
        error.get("row"),
        path,
        source.get("startLine"),
        source.get("endLine"),
    )


def verify_cli(result, expected):
    if result["exit_code"] not in (0, 1):
        raise AssertionError(
            "CLI returned %d; stderr=%s\nstdout=%s"
            % (result["exit_code"], result["stderr"][:1000], result["stdout"][:1000])
        )
    try:
        report = json.loads(result["stdout"])
    except json.JSONDecodeError as exc:
        raise AssertionError(
            "CLI stdout is not JSON (%s): %s" % (exc, result["stdout"][:1000])
        ) from exc
    if not isinstance(report, dict):
        raise AssertionError("CLI JSON is not an object")
    if report.get("complete") is not True:
        raise AssertionError("CLI did not complete: %r" % (report.get("complete"),))
    if not isinstance(report.get("stats"), dict):
        raise AssertionError("CLI JSON has no stats object")
    stats = report["stats"]
    if "peakTempBytes" not in stats:
        raise AssertionError("CLI stats has no peakTempBytes")
    errors = report.get("errors")
    if not isinstance(errors, list):
        raise AssertionError("CLI errors is not an array")
    actual = set()
    for error in errors:
        actual.add(normalize_error(error))
    if len(actual) != len(errors):
        raise AssertionError("CLI returned duplicate diagnostics")
    expected_count = len(expected)
    if report.get("error_count") != expected_count:
        raise AssertionError(
            "error_count=%r, SQLite expected %d" % (report.get("error_count"), expected_count)
        )
    if bool(report.get("ok")) != (expected_count == 0):
        raise AssertionError(
            "ok=%r incompatible with expected error count %d"
            % (report.get("ok"), expected_count)
        )
    expected_exit = 0 if expected_count == 0 else 1
    if result["exit_code"] != expected_exit:
        raise AssertionError(
            "exit code %d, expected %d for %d errors"
            % (result["exit_code"], expected_exit, expected_count)
        )
    if actual != expected:
        missing = sorted(expected - actual)[:5]
        extra = sorted(actual - expected)[:5]
        raise AssertionError(
            "diagnostics differ: missing=%r extra=%r (expected=%d actual=%d)"
            % (missing, extra, len(expected), len(actual))
        )
    return report, stats


def file_sizes(package: Path):
    return {
        name: (package / name).stat().st_size
        for name in ("products.csv", "orders.csv", "shipments.csv")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[100_000, 500_000, 1_000_000],
                        help="reference-row tiers (small values are allowed for CI)")
    parser.add_argument("--memory-mib", type=int, default=4,
                        help="value passed to the CLI's --memory-mib")
    parser.add_argument("--max-errors", type=int, default=100_000,
                        help="minimum CLI --max-errors; raised if needed to retain every expected diagnostic")
    parser.add_argument("--repeat", type=int, default=1,
                        help="CLI runs per tier; reported time/RSS use the median run")
    parser.add_argument("--timeout", type=int, default=600,
                        help="per-CLI-run timeout in seconds")
    parser.add_argument("--baseline-cli", type=Path,
                        help="built 0.14.0 CLI; compare the smallest input below the batch size cap")
    args = parser.parse_args()
    if any(size < 1 for size in args.sizes) or args.max_errors < 1 or args.repeat < 1:
        parser.error("sizes, max-errors and repeat must be positive")
    if args.memory_mib < 1 or args.timeout < 1:
        parser.error("memory-mib and timeout must be positive")

    node = shutil.which("node")
    if node is None:
        raise SystemExit("node executable not found on PATH")
    if not CLI.is_file():
        raise SystemExit("CLI not found: %s" % CLI)
    versions = {
        "python": sys.version.split()[0],
        "node": subprocess.check_output([node, "--version"], text=True).strip(),
        "sqlite": sqlite3.sqlite_version,
        "platform": platform.platform(),
    }
    output = {
        "contract": "node scripts/cli.mjs validate-external PACKAGE --memory-mib N --max-errors N",
        "versions": versions,
        "memory_mib": args.memory_mib,
        "repeat": args.repeat,
        "results": [],
    }
    for count in args.sizes:
        with tempfile.TemporaryDirectory(prefix="mf-external-bench-") as work:
            package = Path(work) / "package"
            expected = generate_fixture(package, Path(work) / "oracle.sqlite", count)
            sizes = file_sizes(package)
            if count >= 1_000_000:
                small = [name for name, size in sizes.items() if size <= 16 * 1024 * 1024]
                if small:
                    raise AssertionError(
                        "million-row files must exceed 16 MiB; too small: %r" % small
                    )
            max_errors = max(args.max_errors, len(expected) + 8)
            package_arg = str(package / "datapackage.json")
            command = [node, str(CLI), "validate-external", package_arg,
                       "--memory-mib", str(args.memory_mib), "--max-errors", str(max_errors)]
            if args.baseline_cli and count == min(args.sizes) and max(sizes.values()) <= 16 * 1024**2:
                result = run_cli_measured([node, str(args.baseline_cli.resolve()), "validate", package_arg], args.timeout)
                baseline = json.loads(result["stdout"])
                assert result["exit_code"] == int(bool(expected))
                assert len(baseline["errors"]) == len(expected)
                assert {normalize_error(e) for e in baseline["errors"]} == expected
                output["batch_baseline"] = {"reference_rows": count, "elapsed_ms": result["elapsed_ms"],
                                            "peak_rss_mib": result["peak_rss_mib"], "errors": len(expected)}
            runs = []
            for _ in range(args.repeat):
                result = run_cli_measured(command, args.timeout)
                report, stats = verify_cli(result, expected)
                runs.append((result, report, stats))
            elapsed = [run[0]["elapsed_ms"] for run in runs]
            rss = [run[0]["peak_rss_mib"] for run in runs]
            temp = [run[2]["peakTempBytes"] for run in runs]
            output["results"].append({
                "reference_rows": count,
                "source_rows": count * 2,
                "expected_errors": len(expected),
                "files": sizes,
                "max_errors": max_errors,
                "elapsed_ms": elapsed,
                "elapsed_ms_median": statistics.median(elapsed),
                "peak_rss_mib": rss,
                "peak_rss_mib_median": statistics.median(rss),
                "peak_temp_bytes_reported": temp,
                "peak_temp_bytes_reported_median": statistics.median(temp),
                "exit_code": runs[-1][0]["exit_code"],
                "error_count": runs[-1][1]["error_count"],
                "complete": runs[-1][1]["complete"],
                "diagnostics_match_sqlite": True,
            })
            print(json.dumps(output["results"][-1], indent=2), file=sys.stderr, flush=True)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
