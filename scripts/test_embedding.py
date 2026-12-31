"""Compile independent MoonBit consumers; optionally replay the previous release's exact sources."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULE = "Kleinrat/frictionless"
CASES_028 = {
    "src/main": ["Table valid: true", "Primary key errors: 0"],
    "examples/standalone-consumer": ["Standalone valid: false", "First code: primary-key-duplicate"],
    "examples/impact-consumer": ["new failures: 1, recoveries: 1", "first affected row: 1"],
    "examples/row-consumer": ["Rows: 100001, errors: 1", "events 100001 id minimum"],
    "examples/relationship-consumer": ["first batch: 0 errors, 2 planned indexes", "teams row 1: lead foreign-key"],
    "examples/snapshot-consumer": ["orders row 2: missing sku"],
    "examples/external-consumer": ["visits row 2, CSV line 3: foreign-key"],
    "examples/index-consumer": ["orders 2 sku foreign-key", "shipments 2 sku foreign-key"],
    "examples/json-consumer": ["JSON array rows valid: true", "JSON object rows valid: true",
                               "Extra property code: extra-property", "Missing product: foreign-key"],
}
CASES_029 = {
    **CASES_028,
    "examples/version-consumer": ["catalog: 1 changed, 1 removed", "order A: target_removed"],
}

CASES_030 = {**CASES_029, "examples/counts-consumer": ["T1: 3 -> 2"]}
CASES_031 = {**CASES_030, "examples/diagnosis-consumer": [
    "group alerts: 0", "missing 001 at line 2 affects order A",
]}

CASES_032 = {**CASES_031, "examples/trace-consumer": [
    "source -> extract (1): direct_broken", "source -> export (2): potential_downstream",
]}


CASES_033 = {**CASES_032, "examples/history-consumer": ["north: 60 rows, alert=true"]}


CASES_034 = {**CASES_033, "examples/window-consumer": ["window: 99 rows, alert=true"]}

CASES_035 = {**CASES_034, "examples/cause-consumer": [
    "contiguous_key_gap 缺失键中有 1 段连续数字编号。",
    "范围筛选或分页边界可能跳过一段编号，编号连续不能证明文件行连续。",
    "按 missing_sequences 的首尾键回查源表及分页条件，核对两侧记录。",
    "equal_count_replacement 主表仍有 3 行，缺失和新增的唯一键各有 2 个。",
    "可能发生换号，也可能同时下架和新增了不同记录。两组键尚未配对。",
    "核对换号映射和独立业务标识，再查上下架记录。不能仅凭行数相等认定已补齐。"
]}


CASES_036 = {**CASES_035, "examples/csv-evidence": [
    "P1 002 -> 004 rekey authorized",
    "  O1 target_removed",
    "P3 - -> 005 added unexplained",
    "P4 003 -> - missing authorized",
    "clean = false"
]}


CASES_037 = {**CASES_036, "examples/native-monitor": None,
                 "examples/monitor-store": ["Supply the JSON request as the last argument"]}


CASES_038 = {**CASES_037, "examples/indexed-monitor": [
    "Pass a JSON transaction or use --stdin on Native"
]}


CASES_039 = {**CASES_038, "examples/lookup-consumer": [
    "Matched: 1, missing: 1", "Detail line 4: east/1"
]}


CASES_040 = {**CASES_039, "examples/code-audit": [
    "IST: 1701 -> 13696", "Old owner referenced: 1"
]}


CASES_041 = {**CASES_040, "examples/export-consumer": [
    "CSV clean: false", "SARIF clean: false", "Missing details: 1, unused masters: 1",
    "Retained CSV examples: 0", "CSV includes raw key: true", "SARIF includes raw key: false",
]}


CASES_042 = {**CASES_041, "examples/sort-consumer": [
    "A,2", "A1", "A10", "A10", "仓库🌊",
]}


CASES_043 = {**CASES_042, "examples/volume-scale": []}

# 0.44.0 shipped the same consumer set as 0.43.0. Replay these exact
# programs from the registry before adding the candidate-only example.
CASES_0441 = {**CASES_043, "examples/lineage-consumer": [
    "catalog.price -> orders.quote (1): direct_mismatch",
    "catalog.price -> invoices.total (2): potential_downstream",
]}


CASES_0447 = {**CASES_0441, "examples/delivery-consumer": [
    "revised files: 2", "verified: true", "old receipt accepted: false",
    "c3268bc31728157aeeacce7795ede550646a3b7d8f839ca55bd6aeb77244b141",
]}


# Freeze the consumer set for each published baseline. Unknown versions must
# never silently fall back to a smaller suite or use candidate-only examples.
RELEASE_CASES = {
    "0.28.0": CASES_028,
    "0.29.0": CASES_029,
    "0.30.0": CASES_030,
    "0.30.1": CASES_030,
    "0.30.2": CASES_030,
    "0.30.3": CASES_030,
    "0.30.4": CASES_030,
    "0.30.5": CASES_030,
    "0.30.6": CASES_030,
    "0.30.7": CASES_030,
    "0.31.0": CASES_031,
    "0.32.0": CASES_032,
    "0.33.0": CASES_033,
    "0.34.0": CASES_034,
    "0.35.0": CASES_035,
    "0.36.0": CASES_036,
    "0.37.0": CASES_037,
    "0.38.0": CASES_038,
    "0.39.0": CASES_039,
    "0.40.0": CASES_040,
    "0.41.0": CASES_041,
    # 0.42.0 was a Git tag only. Its consumer shipped on Mooncakes in 0.43.0.
    "0.43.0": CASES_043,
    "0.44.0": CASES_043,
    "0.44.1": CASES_0441,
    "0.44.2": CASES_0441,
    "0.44.3": CASES_0441,
    "0.44.4": CASES_0441,
    "0.44.5": CASES_0441,
    "0.44.6": CASES_0441,
    "0.44.7": CASES_0447,
    "0.44.8": CASES_0447,
    "0.44.9": CASES_0447,
    "0.45.0": CASES_0447,
    "0.45.1": CASES_0447,
    "0.45.2": CASES_0447,
    "0.45.3": CASES_0447,
    "0.45.4": CASES_0447,
    "0.45.5": CASES_0447,
    "0.45.6": CASES_0447,
    "0.45.7": CASES_0447,
    "0.45.8": CASES_0447,
    "0.45.9": CASES_0447,
    "0.46.0": CASES_0447,
}
CURRENT_CASES = CASES_0447.copy()


def check_registry_cases(package, version, cases):
    available = {case for case in CURRENT_CASES if (package / case / "main.mbt").is_file()}
    if available != cases.keys():
        raise ValueError(f"Consumer set mismatch for {MODULE}@{version}: "
                         f"omitted={sorted(available - cases.keys())}, missing={sorted(cases.keys() - available)}")


def version_of(package):
    manifest = (package / "moon.mod").read_text(encoding="utf-8")
    return re.search(r'^version\s*=\s*"([^"]+)"', manifest, re.M)[1]


def moon(consumer, *args):
    result = subprocess.run(["moon", *args], cwd=consumer, capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"{consumer.name}: moon {' '.join(args)} failed\n{result.stdout}{result.stderr}")
    return result.stdout


def exercise(work, version, cases, *, local=False, historical_sources=None):
    work.mkdir()
    consumers = {}
    for case in cases:
        name = Path(case).name
        consumer = work / name
        consumer.mkdir()
        (consumer / "moon.mod").write_text(
            f'name = "example/frictionless-{name}"\nversion = "0.0.1"\npreferred_target = "js"\n'
            f'import {{ "{MODULE}@{version}" }}\n', encoding="utf-8")
        (consumer / "moon.pkg").write_text(f'import {{ "{MODULE}/src/core" }}\npkgtype(kind: "executable")\n',
                                            encoding="utf-8")
        consumers[case] = consumer
    members = [str(path) for path in consumers.values()]
    if local:
        members.append(str(ROOT))
    (work / "moon.work").write_text("members = " + json.dumps(members) + "\n", encoding="utf-8")

    package = ROOT
    if not local:
        # Materialize the registry dependency before extracting the frozen consumer programs.
        first = next(iter(consumers.values()))
        (first / "main.mbt").write_text("fn main {}\n", encoding="utf-8")
        moon(first, "check", ".", "--target", "js")
        package = work / ".mooncakes" / MODULE
        if version_of(package) != version:
            raise RuntimeError(f"Expected registry {MODULE}@{version}, found {version_of(package)}")
        check_registry_cases(package, version, cases)

    for case, consumer in consumers.items():
        source = (historical_sources or {}).get(case, package / case / "main.mbt")
        shutil.copyfile(source, consumer / "main.mbt")
        if case in ("examples/delivery-consumer", "examples/native-monitor", "examples/monitor-store", "examples/indexed-monitor", "examples/volume-scale"):
            shutil.copyfile(source.with_name("moon.pkg"), consumer / "moon.pkg")
            stub = source.with_name("stdio_chunks.c")
            if case == "examples/indexed-monitor" and stub.is_file():
                shutil.copyfile(stub, consumer / stub.name)
        output = moon(consumer, "run", ".", "--target", "js").splitlines()
        if case == "examples/native-monitor":
            reports = json.loads(output[0])
            assert [r["status"] for r in reports] == [
                "warming_up", "warming_up", "alert", "recovered", "recurring", "recovered"]
            assert [r["open_count"] for r in reports] == [0, 0, 4, 0, 4, 0]
            continue
        if case == "examples/volume-scale":
            result = json.loads(output[0])
            assert result["total"]["drop"] == 9 and len(result["drops"]) == 2
            assert [d["observed"] for d in result["drops"]] == [0, 1]
            continue
        if output != cases[case]:
            raise ValueError(f"{case} with {MODULE}@{version}: expected {cases[case]}, got {output}")
    origin = "checkout" if local else "registry"
    print(f"{len(cases)} independent consumer programs passed with {MODULE}@{version} ({origin}).")
    if historical_sources is not None:
        frozen = len(historical_sources)
        print(f"Replayed {frozen} historical programs and {len(cases) - frozen} candidate-only programs.")
    return package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upgrade-from", metavar="VERSION", choices=RELEASE_CASES,
                        help="Test frozen consumers from Mooncakes 0.28.0 through 0.46.0 (except Git-only 0.42.0)")
    parser.add_argument("--published", action="store_true",
                        help="Resolve the candidate version from Mooncakes instead of the checkout")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="moonfriction-consumers-") as temp:
        work = Path(temp)
        historical_sources = None
        if args.upgrade_from:
            cases = RELEASE_CASES[args.upgrade_from]
            missing = cases.keys() - CURRENT_CASES.keys()
            if missing:
                raise ValueError(f"Missing historical consumers in candidate suite: {sorted(missing)}")
            baseline = exercise(work / "baseline", args.upgrade_from, cases)
            historical_sources = {case: baseline / case / "main.mbt" for case in cases}
        exercise(work / "candidate", version_of(ROOT), CURRENT_CASES, local=not args.published,
                 historical_sources=historical_sources)


if __name__ == "__main__":
    main()
