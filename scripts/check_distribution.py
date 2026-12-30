"""Build and test a package locally. No publish, tag or registry writes."""
import argparse
import json
from hashlib import sha256
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "third_party/sql.js/sql-wasm.js", "third_party/sql.js/sql-wasm.wasm", "third_party/sql.js/LICENSE",
    "third_party/sql.js/AUTHORS", "third_party/sql.js/compiler-rt-LICENSE", "third_party/sql.js/README.md",
    "scripts/rebuild_browser_sqlite.py", "scripts/browser_sqlite.py", "tests/browser/sqlite.mjs",
    "scripts/test_date_interop.py", "scripts/test_date_consumer.py", "scripts/test_portable_guards.mjs",
    "src/core/temporal_literal_case.mbt", "src/api/portable_dates.mbt", "scripts/generate_temporal_case.py",
    "third_party/unicode/LICENSE", "examples/date-consumer/main.mbt", "examples/date-consumer/moon.pkg",
    "examples/date-consumer/moon.mod", "scripts/consumer_airports.py", "docs/CONSUMER-AIRPORTS.md",
    "docs/benchmarks/index-churn-0.45.1.json", "docs/benchmarks/native-mixed-0.45.1.json",
    "src/core/control_json.mbt", "src/core/index_codec.mbt", "src/core/paged_index.mbt",
    "src/core/delivery_monitor_revision.mbt", "native/index_edit.mbt", "native/spill_wbtest.mbt",
    "scripts/verify_distribution.py", "scripts/test_verify_distribution.py", "scripts/distribution_cases.py",
    "scripts/distribution_exchange.py", "scripts/distribution_one_byte.mjs", "scripts/test_native_edits.py",
    "scripts/test_calendar_combinations.py", "scripts/test_upstream_v1.py", "scripts/benchmark_index_churn.py",
    "scripts/test_archive_watch.py", "scripts/test_embedded_audit.py", "docs/VERIFY-DISTRIBUTION.md",
    "docs/ARCHIVE-WATCH.md", "docs/benchmarks/archive-watch.json", "docs/benchmarks/archive-watch-rule.json",
    "docs/SCOPE.md", "docs/SOFTWARE-NOTICES.md", "docs/DATA-SOURCES.md",
    "third_party/frictionless-LICENSE", "third_party/simdutf-LICENSE",
    "third_party/emscripten-LICENSE", "third_party/musl-COPYRIGHT",
    "scripts/test_import_workflows.py", "scripts/test_index_field_migration.py",
    "scripts/package_notices.py", "scripts/test_package_notices.py",
    "examples/frictionless-import/datapackage.json", "examples/frictionless-import/events.csv",
    "src/core/field_policy_wbtest.mbt", "src/core/topology_fragment_wbtest.mbt",
    "docs/UPSTREAM-V1.md", "docs/EMBEDDED-INDEX.md", "docs/MONITOR-REVISION.md",
    "examples/embedded-audit/moon.mod", "examples/embedded-audit/audit.mbt", "examples/embedded-audit/main/moon.pkg",
    "action.yml", "action/index.mjs", "action/bridge/bridge.mbt",
    "native/validation.mbt", "native/validation_output.mbt", "native/external.mbt",
    "native/journal.mbt", "native/journal_wbtest.mbt", "native/spill.mbt", "native/partitions.mbt", "native/replay.mbt",
    "native/index.mbt", "native/index_pages.mbt", "src/core/diagnostic_delta.mbt",
    "src/api/review.mbt", "src/api/review_wbtest.mbt", "src/core/diagnostic_delta_wbtest.mbt",
    "scripts/test_native_validation.py", "scripts/test_native_index.py", "scripts/test_native_journal.py",
    "scripts/check_native_bench.py", "scripts/audit_iris.py", "docs/IRIS-AUDIT.md", "examples/iris-correction/audit.json",
    "scripts/benchmark_native_external.py", "scripts/benchmark_native_index.py",
    "scripts/test_producer.py", "scripts/exchange_api.mjs", "scripts/test_native_exchange.py",
    "scripts/test_frictionless_reexport.py", "scripts/test_exchange_replay.py",
    "src/core/reexport_wbtest.mbt", "scripts/test_descriptor_members.mjs", "scripts/test_utf16_order.py",
    "src/api/descriptor_duplicates_wbtest.mbt", "src/core/descriptor_duplicates_wbtest.mbt",
    "examples/producer/stations.csv", "examples/producer/stations.schema.json", "examples/producer/export.mbt.in",
    "examples/producer/check-changes.yml", "docs/producer.md", "docs/benchmarks/native-exchange.json",
    "docs/benchmarks/native-delivery-0.44.9.json", "docs/NATIVE-VALIDATION.md",
    "docs/DISK-INDEX.md", "docs/benchmarks/native-external-0.45.0.json", "docs/benchmarks/native-index-0.45.0.json",
    "scripts/replay_delivery.py", "scripts/benchmark_native_delivery.py", "scripts/replay_airport_delivery.py", "scripts/test_replay_airport_delivery.py",
    "docs/DELIVERY-REPLAY.md", "docs/benchmarks/airport-delivery-2026-11.json",
    "examples/holdout/delivery/extracts.json",
    *(f"examples/holdout/delivery/{period}-{table}.csv"
      for period in ("before", "after") for table in ("airports", "runways")),
    "examples/delivery-consumer/main.mbt", "examples/delivery-consumer/moon.pkg",
    "src/api/control_json.mbt", "src/api/control_json_wbtest.mbt",
    "src/core/shard_tree.mbt", "src/core/shard_tree_wbtest.mbt", "native/moon.mod",
    "native/moon.pkg", "native/links.c", "native/main.mbt", "native/delivery.mbt",
    "native/files.mbt", "native/compare.mbt", "native/graph.mbt", "native/shards.mbt",
    "native/shards_state_wbtest.mbt", "native/write_state_wbtest.mbt", "scripts/build_native.py", "scripts/package_docs.py", "scripts/test_native.py", "scripts/benchmark_native.py",
    "scripts/test_native_state_limit.py", "docs/benchmarks/native-delivery-0.44.7.json",
    "third_party/go-LICENSE", "native/README.md", "docs/NATIVE-CLI.md",
    "docs/benchmarks/native-airports-0.44.6.json", "docs/benchmarks/native-csv-0.44.6.json",
    "scripts/test_import_policy.py", "scripts/test_temporal_policy.py", "scripts/check_event_comparison.py",
    "src/core/local_bindings.mbt", "src/core/event_comparison.mbt", "src/core/temporal_policy.mbt",
    "docs/TEMPORAL-POLICY.md", "docs/EVENT-COMPARISON.md", "docs/benchmarks/event-comparison-0.44.8.json",
    "docs/benchmarks/native-delivery-0.44.8.json",
    "scripts/interop_matrix.py", "scripts/exchange_writers.py", "scripts/requirements-exchange.txt",
    "docs/INTEROP.md", "docs/benchmarks/interop-v1.json",
    "scripts/events.mjs", "scripts/pair_audit.py", "scripts/pair_oracle.py", "scripts/replay_score_correction.py",
    "scripts/check_grand_prix.py", "examples/pair-audit/grand-prix/datapackage.json", "docs/benchmarks/grand-prix.json",
    "scripts/test_pair_audit.py", "src/core/event_audit.mbt", "src/api/event_audit.mbt",
    "src/core/event_audit_wbtest.mbt", "docs/EVENT-AUDIT.md", "examples/pair-audit/protocol.json",
    "examples/pair-audit/decisions.json", "examples/pair-audit/cuts.json", "examples/pair-audit/change.json",
    "docs/benchmarks/event-calendar-2024-2026.json", "docs/benchmarks/event-calendar-duckdb.json",
    "scripts/lineage-state.mjs", "scripts/test_lineage_state.py", "scripts/benchmark_lineage_state.py",
    "docs/LINEAGE-STATE.md", "docs/benchmarks/lineage-state-0.44.3.jsonl",
    "src/core/lookup_projection.mbt", "scripts/lineage-external.mjs", "scripts/test_lineage_external.py",
    "scripts/benchmark_lineage.py", "scripts/replay_lineage.py", "docs/LINEAGE-SCALE.md",
    "docs/benchmarks/lineage-scale-0.44.2.jsonl", "docs/benchmarks/lineage-airports-2026-11.json",
    "src/core/csv_lineage.mbt", "src/core/csv_lineage_wbtest.mbt", "src/api/csv_trace.mbt",
    "src/core/csv_tokens.mbt", "src/core/csv_tokens_wbtest.mbt", "src/core/shard_integrity.mbt",
    "src/core/shard_integrity_wbtest.mbt", "src/api/shard_integrity.mbt",
    "scripts/shard-integrity.mjs", "scripts/benchmark_shard_integrity.mjs", "scripts/test_shard_integrity.mjs",
    "scripts/test_csv_lineage.py", "scripts/test_csv_parity.mjs", "scripts/test_dialect_tokens.py",
    "scripts/test_normalize_oracle.mjs", "scripts/test_embedding.py", "scripts/trace.mjs",
    "scripts/strict-plan.mjs", "scripts/holdout.py", "scripts/test_holdout.py", "scripts/public_watch.py", "examples/public-watch/sources.json",
    "examples/holdout/pairs.json.gz", "examples/holdout/rule.json", "examples/holdout/sources.json", "examples/holdout/hohhot/plan.json",
    "examples/csv-lineage/plan.json", "examples/lineage-consumer/main.mbt", "examples/lineage-consumer/moon.pkg",
    "docs/CSV-LINEAGE.md", "docs/DIALECT-TOKENS.md", "docs/SHARD-INTEGRITY.md",
    "docs/benchmarks/shard-integrity-100000.json", "docs/HOLDOUT.md", "docs/benchmarks/holdout-2026-11.json",
    "moon.mod", "moon.pkg", "README.md", "LICENSE", "NOTICE.md",
    "src/core/temporal.mbt", "src/core/mixed_package.mbt", "src/api/stream.mbt",
    "action/validator.mjs", "scripts/cli.mjs", "scripts/check_clock_exchange.py",
    "examples/indexed-monitor/stdio_chunks.c", "examples/indexed-monitor/main.mbt",
    "scripts/test_numeric_boundaries.py", "scripts/test_date_any.py", "scripts/benchmark_snapshot_verify.mjs",
    "scripts/test_head_stream.py", "src/core/unicode_decimal.mbt",
    "examples/iris-correction/iris.zip", "examples/iris-correction/COPYING",
    "scripts/test_projection_chunks.py", "scripts/benchmark_index_cascade.py",
    "examples/iana-gate/run.py", "examples/iana-gate/main.mbt", "examples/iana-gate/moon.mod",
    "examples/iana-tzdb/countries.csv", "examples/iana-tzdb/memberships.csv",
}


def check_name(name):
    path = PurePosixPath(name)
    if (path.is_absolute() or path.as_posix() != name or "\\" in name or ":" in name
            or not path.parts or any(s.startswith(".") for s in path.parts)
            or set(path.parts) & {"_build", "work", "__pycache__", "node_modules"}
            or path.name.startswith("SIMULATED-USER-FEEDBACK-")
            or path.suffix in {".pyc", ".log"}):
        raise RuntimeError(f"Unexpected archive member: {name!r}")


def build(scratch):
    # The CLI writes its inventory to stderr on some toolchains. Ignore progress
    # messages by matching actual files. Do not interpret an empty list as success.
    inventory = subprocess.run(["moon", "package", "--list"], cwd=ROOT, check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    files = {s for s in inventory.stdout.splitlines()
             if s and not s.startswith(("/", "..")) and (ROOT / s).is_file()}
    if REQUIRED - files:
        raise RuntimeError(f"Package inventory incomplete. Check the source location and ignore rules: "
                           f"{sorted(REQUIRED - files)}")
    stage = scratch / "source"
    for name in sorted(files):
        check_name(name)
        original = ROOT / name
        if original.resolve() != original:
            raise RuntimeError(f"Unexpected source symlink: {name}")
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(original, dest)
    for name in (".gitignore", ".moonignore"):
        shutil.copyfile(ROOT / name, stage / name)
    # Check exclusions even on CI where no local notes or caches exist.
    for rel in ("reviews/SIMULATED-USER-FEEDBACK-probe.md", "work/probe.txt",
                "examples/iana-gate/_build/probe.txt", "scripts/__pycache__/probe.pyc"):
        file = stage / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("must remain outside the distribution\n", encoding="utf-8")
    subprocess.run(["moon", "package"], cwd=stage, check=True)
    archive, = (stage / "_build/publish").glob("*.zip")
    unpacked = scratch / "unpacked"
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        if len(names) != len(set(names)) or set(names) != files:
            raise RuntimeError(f"Archive inventory differs: {sorted(files ^ set(names))[:15]}")
        for name in names:
            if zipped.read(name) != (ROOT / name).read_bytes():
                raise RuntimeError(f"Packaged content changed: {name}")
        zipped.extractall(unpacked)
    print(f"{archive.name}: {len(names)} verified files, SHA-256 {sha256(archive.read_bytes()).hexdigest()}",
          flush=True)
    return unpacked, archive


def verify_unpacked(unpacked):
    if not (unpacked / "_build/js/release/build/src/api/api.js").exists():
        first = subprocess.run(["node", "scripts/cli.mjs", "validate", "examples/shop/datapackage.json"],
                               cwd=unpacked, capture_output=True, text=True)
        if first.returncode != 2 or "sh scripts/build.sh" not in json.loads(first.stderr)["error"]:
            raise RuntimeError(f"Missing CLI build guidance: {first.stderr[:500]}")
    for command in [
        ["moon", "build", "--release", "--target", "native", "examples/indexed-monitor"],
        [sys.executable, "scripts/test_projection_chunks.py"],
        [sys.executable, "scripts/test_head_stream.py"],
        [sys.executable, "scripts/check_clock_exchange.py"],
        [sys.executable, "examples/iana-gate/run.py", "--local", "."],
        ["moon", "build", "--release", "--target", "js", "src/api"],
        ["moon", "run", "examples/delivery-consumer", "--target", "js"],
        ["moon", "run", "examples/lineage-consumer", "--target", "native"],
        [sys.executable, "scripts/test_csv_lineage.py"],
        [sys.executable, "scripts/test_lineage_external.py"],
        [sys.executable, "scripts/test_lineage_state.py"],
        [sys.executable, "scripts/interop_matrix.py"],
        [sys.executable, "scripts/test_import_policy.py"],
        [sys.executable, "scripts/check_event_comparison.py"],
        [sys.executable, "scripts/test_pair_audit.py"],
        [sys.executable, "scripts/check_grand_prix.py"],
        ["node", "scripts/test_csv_parity.mjs"],
        # The full corruption suite exercises POSIX process interruption.
        (["node", "scripts/benchmark_shard_integrity.mjs", "--shards", "17", "--changes", "2"]
         if sys.platform == "win32" else ["node", "scripts/test_shard_integrity.mjs"]),
        [sys.executable, "scripts/holdout.py"],
        [sys.executable, "scripts/replay_delivery.py"],
        [sys.executable, "scripts/test_replay_airport_delivery.py"],
        [sys.executable, "examples/iris-correction/run.py", "--check"],
        [sys.executable, "scripts/audit_iris.py"],
        ["node", "scripts/cli.mjs", "validate", "examples/iana-tzdb/datapackage.json"],
        [sys.executable, "scripts/test_numeric_boundaries.py"],
        ["node", "scripts/benchmark_snapshot_verify.mjs"],
        [sys.executable, "scripts/test_public_watch.py"],
    ]:
        subprocess.run(command, cwd=unpacked, check=True)
    print("Unpacked Native, clock API, MoonFrame, CLI, dialect, lineage, shard, holdout and public watch passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", type=Path, help="retain the checked local archive in a new file")
    mode.add_argument("--unpacked", action="store_true", help="build and test an extracted source package without repacking")
    args = parser.parse_args()
    if args.unpacked:
        verify_unpacked(ROOT)
        return
    if not all((ROOT / name).is_file() for name in (".gitignore", ".moonignore")):
        parser.error("Repacking requires the Git checkout with .gitignore and .moonignore. "
                     "To test the extracted source, run python3 scripts/check_distribution.py --unpacked")
    if args.save and args.save.exists():
        parser.error("Choose an unused output file")
    with tempfile.TemporaryDirectory(prefix="frictionless-dist-") as folder:
        unpacked, archive = build(Path(folder))
        verify_unpacked(unpacked)
        if args.save:
            with archive.open("rb") as src, args.save.open("xb") as dst:
                shutil.copyfileobj(src, dst)


if __name__ == "__main__":
    main()
