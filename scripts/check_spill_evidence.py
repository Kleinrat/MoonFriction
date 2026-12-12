"""Audit the pinned sort evidence and optionally the outputs of a new run."""
import argparse
import json
from pathlib import Path
import statistics

from test_external_transit import ARCHIVE_SHA

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "docs/benchmarks/spill-memory-0.42.0.json"
FIELDS = ("input_sha256", "stdout_sha256", "diagnostics_verified", "resources", "stats")


def contract(case):
    return tuple(case[k] for k in FIELDS)


def validate(evidence):
    paired, repeat, small = [evidence[k] for k in ("paired", "repeat16", "runtime")]
    assert [d["rounds"] for d in (paired, repeat, small)] == [4, 4, 2]
    assert [paired["builds"][k]["version"] for k in ("baseline", "candidate")] == ["0.41.0", "0.42.0"]
    assert paired["archive"]["archive_sha256"] == ARCHIVE_SHA
    assert paired["archive"]["injected"]["source"] == {
        "path": "stop_times.txt", "startLine": 1668262, "endLine": 1668262}
    assert paired["archive"]["injected"]["field"] == "stop_id"
    assert [(c["name"], c["memory_mib"], c["diagnostics_verified"]) for c in paired["cases"]] == [
        ("synthetic", 4, 6000), ("synthetic", 16, 6000),
        ("mbta-original", 4, 0), ("mbta-injected", 4, 1)]
    assert [c["resources"][-1]["rows"] for c in paired["cases"]] == [1000000, 1000000, 1668260, 1668261]
    assert paired["cases"][0]["input_sha256"] == paired["cases"][1]["input_sha256"]
    assert len(repeat["cases"]) == 1 and repeat["cases"][0]["memory_mib"] == 16
    assert contract(repeat["cases"][0]) == contract(paired["cases"][1])
    assert [c["memory_mib"] for c in small["cases"]] == [4, 16]
    assert small["cases"][0]["input_sha256"] == small["cases"][1]["input_sha256"]
    for data in (paired, repeat, small):
        assert all(data[k] == paired[k] for k in ("builds", "platform", "node", "sqlite", "python"))
        for case in data["cases"]:
            if data is small:
                assert case["diagnostics_verified"] == 1080
                assert case["resources"][-1]["rows"] == 180000
            flags = [[], ["--max-semi-space-size=2"]] if data is small else [[]]
            assert [r["node_flags"] for r in case["runs"]] == flags
            for run in case["runs"]:
                samples = run["samples"]
                assert [s["tool"] for s in samples] == ["baseline", "candidate", "candidate", "baseline"] * (data["rounds"] // 2)
                for tool in ("baseline", "candidate"):
                    for key in ("peak_rss_mib", "elapsed_ms"):
                        vals = [s[key] for s in samples if s["tool"] == tool]
                        assert min(vals) > 0 and round(statistics.median(vals), 3) == run["medians"][tool][key]
    return {(c["name"], c["memory_mib"]): contract(c) for c in paired["cases"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="New million-row benchmark, optional MBTA archive")
    if not __debug__:
        parser.error("Python assertions must be enabled")
    args = parser.parse_args()
    expected = validate(json.loads(BENCH.read_bytes()))
    if args.replay:
        cases = json.loads(args.replay.read_bytes())["cases"]
        assert cases
        for case in cases:
            assert contract(case) == expected[case["name"], case["memory_mib"]]
    print("Verified run order, medians, flags, repeat digests and MBTA control.")
