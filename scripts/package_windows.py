"""Build the offline Windows x64 CLI with the exact Node runtime used to test it."""
import argparse
from package_docs import markdown, source_inventory
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
API = "_build/js/release/build/src/api/api.js"
HOST = ("cli.mjs", "events.mjs", "lineage-state.mjs", "lineage-external.mjs", "strict-plan.mjs", "shard-integrity.mjs", "code-drift.mjs", "row-blocks.mjs", "row-delta.mjs", "row-changes.mjs", "evidence.mjs", "monitor.mjs", "monitor-external.mjs", "monitor-state.mjs", "trace-external.mjs", "manifest-external.mjs", "disk-csv.mjs", "manifest.mjs", "trace.mjs", "diagnose-external.mjs", "external.mjs", "spill.mjs", "index-snapshot.mjs", "snapshot-store.mjs")
DIAGNOSIS_DOCS = (
    "docs/DATA-SOURCES.md", "docs/SOFTWARE-NOTICES.md", "docs/UPSTREAM-V1.md",
    "examples/frictionless-import/datapackage.json", "examples/frictionless-import/events.csv",
    "docs/EVENT-AUDIT.md", "docs/benchmarks/event-calendar-2024-2026.json", "docs/benchmarks/event-calendar-duckdb.json",
    "docs/LINEAGE-STATE.md", "docs/benchmarks/lineage-state-0.44.3.jsonl",
    "docs/LINEAGE-SCALE.md", "docs/benchmarks/lineage-scale-0.44.2.jsonl",
    "docs/benchmarks/lineage-airports-2026-11.json",
    "docs/CSV-LINEAGE.md", "docs/DIALECT-TOKENS.md", "docs/SHARD-INTEGRITY.md",
    "docs/benchmarks/shard-integrity-100000.json",
    "examples/lineage-consumer/main.mbt", "examples/lineage-consumer/moon.pkg",
    "examples/openflights/README.md", "examples/openflights/DATA-LICENSE",
    "examples/openflights/before.csv", "examples/openflights/after.csv", "examples/openflights/ends.csv",
    "examples/openflights/ends.schema.json", "examples/openflights/replay.py", "docs/CODE-DRIFT.md",
    "docs/ROW-DELTA.md", "docs/CSV-EVIDENCE.md", "docs/DIFFERENTIAL.md",
    "docs/benchmarks/row-delta-0.36.0.jsonl", "docs/benchmarks/differential-0.36.0.json",
    "docs/benchmarks/differential-self-test-0.36.0.json",
    "docs/MONITOR-SCALE.md", "docs/CSV-MONITOR.md", "docs/DELIVERY-SCALE.md",
    "docs/CSV-TRACE.md", "docs/CSV-MANIFEST.md", "docs/CSV-EXTERNAL-DIAGNOSIS.md",
    "docs/zh/windows.md", "docs/benchmarks/monitor-0.34.0.jsonl",
    "docs/benchmarks/monitor-burst-0.34.0.json", "docs/benchmarks/monitor-transit-0.35.0.json",
    "docs/MONITOR-INCREMENTAL.md", "docs/MONITOR-CAUSES.md", "docs/MONITOR-PEERS.md",
    "docs/benchmarks/monitor-incremental-0.35.0.jsonl", "docs/benchmarks/monitor-peers-0.35.0.json",
    "examples/cause-consumer/main.mbt", "examples/cause-consumer/moon.pkg",
    "docs/benchmarks/delivery-0.33.0.jsonl",
    "examples/window-consumer/main.mbt", "examples/window-consumer/moon.pkg",
    "examples/history-consumer/main.mbt", "examples/history-consumer/moon.pkg",
)
STORE_EXAMPLES = tuple("examples/store-counts/" + name for name in (
    "before.csv", "after.csv", "before-orders.csv", "after-orders.csv",
))


def build(out):
    platform, arch, node_version, executable = json.loads(subprocess.check_output(
        ["node", "-p", "JSON.stringify([process.platform,process.arch,process.version,process.execPath])"],
        encoding="utf-8",
    ))
    if (platform, arch) != ("win32", "x64") or not re.fullmatch(r"v24\.\d+\.\d+", node_version):
        raise SystemExit("Package on Windows x64 with Node.js 24.x")
    node = Path(executable)
    node_license = node.with_name("LICENSE")
    if node_license.is_file():
        notices = node_license.read_bytes()
    else:
        with urlopen(f"https://raw.githubusercontent.com/nodejs/node/{node_version}/LICENSE", timeout=30) as response:
            notices = response.read()
    if b"OpenSSL" not in notices or b"Node.js" not in notices:
        raise ValueError("Expected the Node.js distribution license with third-party notices")

    sources = source_inventory(ROOT)
    version = re.search(r'^version = "([^"]+)"', sources["moon.mod"].read_text(), re.M)[1]
    core = Path(os.environ["MOON_HOME"]) / "lib/core"
    files = {name: sources[name] for name in ("LICENSE", "NOTICE.md", "package.json", "docs/CSV-DIAGNOSIS.md", *DIAGNOSIS_DOCS, *STORE_EXAMPLES)}
    files.update({f"scripts/{name}": sources[f"scripts/{name}"] for name in HOST})
    for directory in ("examples/pair-audit", "examples/csv-lineage", "examples/corrections/timetable", "examples/csv-evidence", "examples/csv-monitor", "examples/csv-trace", "examples/csv-manifest", "examples/shop", "examples/broken-foreign-key", "examples/escaped-csv", "examples/row-rules",
                      "examples/csv-versions", "examples/store-counts", "examples/transit-replay/week-1",
                      "examples/transit-replay/missing-stop", "third_party"):
        files.update((key, path) for key, path in sources.items()
                     if key.startswith(directory + "/") and not key.startswith("third_party/sql.js/"))
    for name in ("schema.json", "single-country.schema.json", "zones.csv", "countries.csv", "memberships.csv"):
        sample = f"examples/iana-tzdb/{name}"
        files[sample] = sources[sample]
    files.update({
        API: ROOT / API,
        "README.md": sources["docs/zh/windows.md"],
        "runtime/node.exe": node,
        "third_party/moonbit-core-LICENSE": core / "LICENSE",
        "third_party/moonbit-core-NOTICE": core / "NOTICE",
        "third_party/moonschema-LICENSE": ROOT / ".mooncakes/moonbitstack/moonschema/LICENSE",
    })
    launcher = ('@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                '"%~dp0runtime\\node.exe" "%~dp0scripts\\{script}" %*\r\nexit /b %ERRORLEVEL%\r\n')
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f"MoonFriction-{version}-windows-x64.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        for name, path in files.items():
            if name.endswith(".md"):
                text = markdown(ROOT, name, files, version, sources)
                if name == "README.md":
                    text = "本压缩包自带 Node，请从下方 `.cmd` 命令开始。\n\n" + text
                bundle.writestr("MoonFriction/" + name, text)
            else:
                bundle.write(path, "MoonFriction/" + name)
        bundle.writestr("MoonFriction/moonfriction.cmd", launcher.format(script="cli.mjs"))
        bundle.writestr("MoonFriction/shard-integrity.cmd", launcher.format(script="shard-integrity.mjs"))
        bundle.writestr("MoonFriction/runtime/LICENSE", notices)
        bundle.writestr("MoonFriction/runtime/VERSION", node_version + "\n")
    print(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    build(parser.parse_args().output_directory)
