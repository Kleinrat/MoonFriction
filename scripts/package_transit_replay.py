"""Bundle the offline transit exercise and verify it from a clean extraction."""
import argparse
import json
import os
import re
from package_docs import markdown, source_inventory
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from package_windows import API, HOST, STORE_EXAMPLES, DIAGNOSIS_DOCS

ROOT = Path(__file__).resolve().parents[1]


def package(destination):
    sources = source_inventory(ROOT)
    files = {
        name: sources[name] for name in [
            "docs/TEMPORAL-POLICY.md", "docs/EVENT-COMPARISON.md", "docs/benchmarks/event-comparison-0.44.8.json",
            "docs/NATIVE-VALIDATION.md", "docs/DISK-INDEX.md", "docs/benchmarks/native-exchange.json",
            "docs/benchmarks/index-churn-0.45.1.json", "docs/benchmarks/native-mixed-0.45.1.json",
            "docs/benchmarks/native-external-0.45.0.json", "docs/benchmarks/native-index-0.45.0.json",
            "docs/INTEROP.md", "docs/benchmarks/interop-v1.json", "docs/COMPATIBILITY.md", "docs/CONFORMANCE.md",
            "docs/SPILL-MEMORY.md", "docs/benchmarks/spill-memory-0.42.0.json",
            "docs/EXPORT-MEMORY.md", "docs/benchmarks/export-memory-0.41.0.json",
            "docs/SAME-TASK.md", "docs/benchmarks/lookup-memory-0.39.0.json",
            "docs/benchmarks/same-task-0.38.0.json", "docs/benchmarks/same-task-0.39.0.json",
            "docs/IRIS-AUDIT.md", "docs/HOLDOUT.md", "docs/DELIVERY-REPLAY.md", "docs/benchmarks/airport-delivery-2026-11.json", "docs/benchmarks/holdout-2026-11.json", "docs/PUBLIC-WATCH.md", "docs/benchmarks/public-watch-0.38.0.json",
            "docs/benchmarks/grand-prix.json", "docs/CORRECTIONS.md", "docs/benchmarks/corrections-0.45.2.json",
            "docs/PUBLIC-BENCHMARK.md", "docs/benchmarks/public-0.33.0.json",
            "examples/austria-correction/DATA-LICENSE", "examples/austria-correction/README.md",
            "examples/iana-tzdb/zones.csv", "examples/iana-tzdb/memberships.csv", "examples/iana-tzdb/countries.csv",
            "examples/iana-tzdb/README.md", "examples/iana-tzdb/datapackage.json", "examples/iana-tzdb/relations.json",
            "examples/iana-tzdb/schema.json", "examples/iana-tzdb/single-country.schema.json", "examples/iana-tzdb/prepare.py",
            "package.json", "moon.mod", "NOTICE.md", "LICENSE",
            "docs/TRANSIT-REPLAY.md", "docs/CSV-COUNTS.md", "docs/benchmarks/transit-replay-manifest.json",
            "docs/benchmarks/transit-replay-0.28.0.json", "docs/benchmarks/diagnosis-0.32.0.jsonl",
            "docs/benchmarks/diagnosis-mbta-0.32.0.json", "docs/CSV-DIAGNOSIS.md", *DIAGNOSIS_DOCS, *STORE_EXAMPLES,
        ]
    }
    for name in (*HOST, "test_import_policy.py", "test_temporal_policy.py", "check_event_comparison.py", "interop_matrix.py", "exchange_writers.py", "conformance.py", "requirements-exchange.txt",
                 "check_grand_prix.py", "pair_audit.py", "pair_oracle.py", "replay_score_correction.py", "test_pair_audit.py", "benchmark_lineage_state.py", "test_lineage_state.py", "test_lineage_external.py", "benchmark_lineage.py", "replay_lineage.py", "test_csv_lineage.py", "test_shard_integrity.mjs", "benchmark_shard_integrity.mjs",
                 "test_csv_parity.mjs", "test_dialect_tokens.py", "test_normalize_oracle.mjs", "audit_iris.py", "check_native_bench.py", "holdout.py", "test_holdout.py", "replay_airport_delivery.py", "test_replay_airport_delivery.py",
                 "check_spill_evidence.py", "test_spill_order.mjs", "benchmark_spill_memory.py", "test_external_transit.py", "test_stream_exports.py", "benchmark_export_memory.py", "test_code_drift.py", "test_projected_scan.mjs", "benchmark_lookup_memory.py", "check_lookup_evidence.py", "benchmark_same_task.py",
                 "requirements-same-task.txt", "same_task_worker.py", "test_lookup_parity.mjs",
                 "test_same_task.py", "public_watch.py", "test_public_watch.py", "replay_corrections.py", "test_row_delta.py", "test_row_blocks.mjs", "test_evidence.py", "benchmark_row_delta.py",
                 "differential.py", "differential.mjs", "differential_cases.py", "requirements-reference.txt", "benchmark_monitor_incremental.py", "benchmark_monitor_peers.py",
                 "test_monitor_incremental.py", "test_monitor_causes.py", "test_monitor_peers.py",
                 "benchmark_monitor_scale.py", "benchmark_monitor_burst.py", "test_monitor_external.py",
                 "test_manifest_external.py", "test_trace_external.py", "test_csv_monitor.py",
                 "test_monitor_transit.py", "test_monitor_series.py", "benchmark_delivery_scale.py",
                 "benchmark_public.py", "test_public_benchmark.py", "test_diagnosis_transit.py", "replay_delivery.py", "test_csv_manifest.py", "test_csv_trace.py", "test_diagnose_external.py", "benchmark_diagnose_external.py", "benchmark_external.py", "compare_transit_replay.py", "replay_transit.py", "fetch_transit_replay.py", "test_transit_replay.py", "test_csv_counts.py", "test_csv_diagnosis.py"):
        files["scripts/" + name] = sources["scripts/" + name]
    for directory in ("examples/pair-audit", "examples/csv-lineage", "examples/holdout", "examples/annotated-csv", "examples/shop",
                      "examples/iris-correction", "examples/public-watch", "examples/corrections", "examples/csv-evidence", "examples/csv-monitor", "examples/public-benchmark", "examples/csv-trace", "examples/csv-manifest", "examples/transit-replay", "examples/store-counts", "third_party", "action/notices"):
        files.update((key, path) for key, path in sources.items()
                     if key.startswith(directory + "/") and not key.startswith("third_party/sql.js/"))
    files[API] = ROOT / API
    files["third_party/moonschema-LICENSE"] = ROOT / ".mooncakes/moonbitstack/moonschema/LICENSE"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        working = Path(temp)
        archive = working / "replay.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            version = re.search(r'^version = "([^"]+)"', sources["moon.mod"].read_text(), re.M)[1]
            for name, source in files.items():
                if name.endswith(".md"):
                    bundle.writestr(name, markdown(ROOT, name, files, version, sources))
                else:
                    bundle.write(source, name)
            bundle.writestr("README.txt", "需要 Node.js 24 和 Python 3.9 或更高版本。原生校验请另下载原生包，测站接入和原生基准复跑还需同版本源码。\n"
                            "python3 scripts/replay_score_correction.py 和 python3 scripts/check_grand_prix.py 核对主表、明细和积分表。见 docs/EVENT-AUDIT.md。\n"
                            "python3 scripts/test_csv_lineage.py 核对字段变化、复制差异与下游路径。用法见 docs/CSV-LINEAGE.md。\n"
                            "python3 scripts/holdout.py 复查留出样本。数据与规则见 examples/holdout。\n"
                            "python3 scripts/replay_airport_delivery.py 复验同样大小的跑道表如何漏报。见 docs/DELIVERY-REPLAY.md。\n"
                            "node scripts/test_csv_parity.mjs 核对多字符分隔符和终止符。用法见 docs/DIALECT-TOKENS.md。\n"
                            "node scripts/benchmark_shard_integrity.mjs 检查分片更新与全量重建。用法见 docs/SHARD-INTEGRITY.md。\n"
                            "以上命令使用随包提供的 JS 构建，无需再次编译 MoonBit。\n"
                            "python3 examples/iris-correction/run.py --check 离线复核 Iris 历史更正和聚类得分。用 python3 scripts/audit_iris.py 核对旧表复核名单。\n"
                            "node scripts/test_spill_order.mjs 验证外存排序与分块边界。\n"
                            "python3 scripts/test_stream_exports.py 复验两表导出与失败清理。\n"
                            "python3 examples/openflights/replay.py 核对编号改归与历史引用。\n"
                            "首次联网执行 python3 scripts/benchmark_public.py --download --cache DIR。保留缓存后可去掉 --download 离线复验。\n"
                            "python3 scripts/test_csv_monitor.py 复验七天监控、补交和复发。\n"
                            "python3 scripts/test_monitor_external.py 对照内存与磁盘监控结果。\n"
                            "运行 python3 scripts/test_public_watch.py 离线验证机场变更，见 docs/PUBLIC-WATCH.md。\n"
                            "运行 python3 scripts/replay_corrections.py 离线核对七组公开更正和一组合成时刻表，详见 docs/CORRECTIONS.md。\n"
                            "逐行增量、身份复核与差分实验见 docs/ROW-DELTA.md、docs/CSV-EVIDENCE.md、docs/DIFFERENTIAL.md。\n"
                            "python3 scripts/test_monitor_incremental.py 检查断点续算，异常排查见 docs/MONITOR-CAUSES.md。\n"
                            "外部工具版本和可选安装说明见 docs/MONITOR-PEERS.md。\n"
                            "python3 scripts/benchmark_monitor_scale.py 在 macOS 或 Linux 上验证连续交付。\n"
                            "完整千万行实验和大批异常复验见 docs/MONITOR-SCALE.md。\n"
                            "python3 scripts/benchmark_delivery_scale.py 在 macOS 或 Linux 复验外存模式。\n"
                            "在解压目录运行 python3 scripts/test_transit_replay.py 即可离线核对三期样例。\n"
                            "运行 node scripts/cli.mjs validate examples/frictionless-import/datapackage.json 查看两条告警。用 --strict 核对两个类型错误。详见 docs/UPSTREAM-V1.md。\n"
                            "运行 python3 scripts/interop_matrix.py 复验导入边界，详见 docs/INTEROP.md。\n"
                            "运行 python3 scripts/test_csv_counts.py 可核对公交缺站和门店分组的条数变化。\n"
                            "运行 python3 scripts/test_csv_diagnosis.py 可核对具体缺失记录与下游引用。\n"
                            "运行 python3 scripts/replay_delivery.py 复验交付异常、多表影响和恢复。\n"
                            "诊断命令的用法见 docs/CSV-DIAGNOSIS.md。\n"
                            "完整五期公交数据的下载与复跑命令见 docs/TRANSIT-REPLAY.md。\n")
        extracted = working / "extracted"
        with ZipFile(archive) as bundle:
            bundle.extractall(extracted)
        example = ["node", "scripts/cli.mjs", "validate", "examples/frictionless-import/datapackage.json"]
        compatible = json.loads(subprocess.check_output(example, cwd=extracted))
        if (not compatible["ok"] or compatible["warning_count"] != 2
                or {w["code"] for w in compatible["warnings"]} != {"datetime-no-zone", "topojson-fragment"}):
            raise RuntimeError("Missing compatibility warnings in the offline package")
        strict = subprocess.run([*example, "--strict"], cwd=extracted, stdout=subprocess.PIPE)
        if strict.returncode != 1 or [e["code"] for e in json.loads(strict.stdout)["errors"]] != ["type", "type"]:
            raise RuntimeError("Unexpected strict result in the offline package")
        subprocess.run(["node", "scripts/cli.mjs", "reconcile", "examples/iana-tzdb/countries.csv",
                        "examples/iana-tzdb/memberships.csv", "--key", "country", "country", "--format", "csv"],
                       cwd=extracted, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([sys.executable, "scripts/test_import_policy.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/check_event_comparison.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/interop_matrix.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_lineage_external.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_lineage_state.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_pair_audit.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/check_grand_prix.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_csv_lineage.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/holdout.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_replay_airport_delivery.py"], cwd=extracted, check=True)
        subprocess.run(["node", "scripts/test_csv_parity.mjs"], cwd=extracted, check=True)
        if sys.platform == "win32":
            subprocess.run(["node", "scripts/benchmark_shard_integrity.mjs", "--shards", "17", "--changes", "2"],
                           cwd=extracted, check=True)
        else:
            subprocess.run(["node", "scripts/test_shard_integrity.mjs"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "examples/iris-correction/run.py", "--check"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/audit_iris.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_stream_exports.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "examples/openflights/replay.py"], cwd=extracted, check=True)
        subprocess.run(["node", "scripts/test_spill_order.mjs"], cwd=extracted, check=True)
        subprocess.run(["node", "scripts/test_projected_scan.mjs"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_public_watch.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/replay_corrections.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_transit_replay.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_csv_counts.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_csv_diagnosis.py"], cwd=extracted, check=True)
        subprocess.run(["node", "scripts/test_row_blocks.mjs"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/differential.py", "--quick", "--out", "diff"],
                       cwd=extracted, check=True)
        for name in ("test_row_delta", "test_evidence", "test_csv_monitor", "test_monitor_external", "test_monitor_incremental", "test_monitor_causes",
                     "test_monitor_peers", "test_csv_manifest", "test_csv_trace", "test_diagnose_external", "replay_delivery"):
            subprocess.run([sys.executable, f"scripts/{name}.py"], cwd=extracted, check=True)
        cache = Path(os.environ.get("MF_AUSTRIA_CACHE", ROOT / "work/austria-cache")).resolve()
        subprocess.run([sys.executable, "scripts/benchmark_public.py", "--download",
                        "--cache", str(cache), "--report", "evidence.json"],
                       cwd=extracted, check=True)
        if sys.platform.startswith(("darwin", "linux")):
            for exercise in ("benchmark_row_delta", "benchmark_monitor_scale", "benchmark_monitor_burst", "benchmark_monitor_incremental"):
                subprocess.run([sys.executable, f"scripts/{exercise}.py"], cwd=extracted, check=True)
            subprocess.run([sys.executable, "scripts/benchmark_delivery_scale.py"],
                           cwd=extracted, check=True)
        archive.replace(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    package(parser.parse_args().destination)
