"""Bundle the offline transit exercise and verify it from a clean extraction."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from package_windows import API, HOST, STORE_EXAMPLES

ROOT = Path(__file__).resolve().parents[1]


def package(destination):
    files = {
        name: ROOT / name for name in [
            API, "package.json", "moon.mod", "NOTICE.md", "LICENSE",
            "docs/TRANSIT-REPLAY.md", "docs/CSV-COUNTS.md", "docs/benchmarks/transit-replay-manifest.json",
            "docs/benchmarks/transit-replay-0.28.0.json", "docs/CSV-DIAGNOSIS.md", *STORE_EXAMPLES,
        ]
    }
    for name in (*HOST, "benchmark_external.py", "compare_transit_replay.py", "replay_transit.py", "fetch_transit_replay.py", "test_transit_replay.py", "test_csv_counts.py", "test_csv_diagnosis.py"):
        files["scripts/" + name] = ROOT / "scripts" / name
    for directory in ("examples/transit-replay", "examples/store-counts", "third_party", "action/notices"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file():
                files[path.relative_to(ROOT).as_posix()] = path
    files["third_party/moonschema-LICENSE"] = ROOT / ".mooncakes/moonbitstack/moonschema/LICENSE"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        working = Path(temp)
        archive = working / "replay.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            for name, source in files.items():
                bundle.write(source, name)
            bundle.writestr("README.txt", "需要 Node.js 24 和 Python 3.9 或更高版本。\n"
                            "在解压目录运行 python3 scripts/test_transit_replay.py 即可离线核对三期样例。\n"
                            "运行 python3 scripts/test_csv_counts.py 可核对公交缺站和门店分组的条数变化。\n"
                            "运行 python3 scripts/test_csv_diagnosis.py 可核对具体缺失记录与下游引用。\n"
                            "诊断命令的用法见 docs/CSV-DIAGNOSIS.md。\n"
                            "完整五期公交数据的下载与复跑命令见 docs/TRANSIT-REPLAY.md。\n")
        extracted = working / "extracted"
        with ZipFile(archive) as bundle:
            bundle.extractall(extracted)
        subprocess.run([sys.executable, "scripts/test_transit_replay.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_csv_counts.py"], cwd=extracted, check=True)
        subprocess.run([sys.executable, "scripts/test_csv_diagnosis.py"], cwd=extracted, check=True)
        archive.replace(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    package(parser.parse_args().destination)
