"""Recompute medians and bind the stored comparison to its input source files."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]


def sections(report):
    for window in report["window"]:
        yield ("window", window["groups"], window["periods"], window["order"]), window
    for state in report["index"]:
        for stage in ("projection", "stage"):
            yield (stage, state["rows"], state["groups"], state["prior_findings"]), state[stage]


def check(report, cascade, *, count=20000):
    assert report["rounds"] == 4
    assert [(w["groups"], w["periods"], w["order"]) for w in report["window"]] == [
        (50000, 8, "sorted"), (50000, 8, "reverse"), (5000, 64, "sorted")]
    assert [(s["rows"], s["groups"], s["prior_findings"]) for s in report["index"]] == [
        (10000, 1, 0), (10000, 10000, 0), (10000, 10000, 1)]
    for rel in ("examples/volume-scale/main.mbt", "src/core/csv_monitor.mbt",
                "src/core/delivery_store.mbt", "src/core/delivery_index.mbt", "scripts/indexed_monitor.py",
                "examples/indexed-monitor/main.mbt", "examples/indexed-monitor/moon.pkg",
                "examples/indexed-monitor/stdio_chunks.c"):
        assert sha256((ROOT / rel).read_bytes()).hexdigest() == report["sources"]["candidate"][rel], rel
    assert report["window"][0]["sha256"] == report["window"][1]["sha256"]
    assert cascade["rounds"] == 4 and cascade["children"] == count
    assert cascade["reports"] == 7 and cascade["evidence"] == count + 3
    assert list(cascade["measurements"]) == ["create", "delete", "repair", "repeat"]
    for tool in ("baseline", "candidate"):
        for name, value in cascade["sources"][tool].items():
            assert value == report["sources"][tool][name], name
    hashes = {}
    for key, data in [*sections(report), *cascade["measurements"].items()]:
        hashes[key] = data["sha256"]
        seq = data["samples"]
        assert [s["tool"] for s in seq] == ["baseline", "candidate", "candidate", "baseline"] * 2
        for tool in ("baseline", "candidate"):
            for metric in ("peak_rss_mib", "elapsed_ms"):
                vals = [s[metric] for s in seq if s["tool"] == tool]
                assert min(vals) > 0 and round(median(vals), 3) == data["medians"][tool][metric]
    return hashes


def check_tables(markdown, report, cascades):
    rows = list(report["window"])
    for stage in ("projection", "stage"):
        rows.extend(state[stage] for state in report["index"])
    for cascade in cascades:
        rows.extend(cascade["measurements"].values())
    published = [line.split("|")[2:4] for line in markdown.splitlines()
                 if line.startswith("| ") and line.count("→") == 2 and line.split("|")[2].strip()[:1].isdigit()]
    assert len(published) == len(rows), "Unexpected number of published measurements"
    for i, (columns, row) in enumerate(zip(published, rows), 1):
        for value, metric in zip(columns, ("peak_rss_mib", "elapsed_ms")):
            expected = " → ".join(f'{row["medians"][tool][metric]:.3f}' for tool in ("baseline", "candidate"))
            assert value.strip() == expected, f"VOLUME-MEMORY.md row {i} {metric}: expected {expected}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, help="Repeat with the default group counts and one or more rounds")
    parser.add_argument("--large", type=Path, help="Replay the 50,000-child scenario")
    parser.add_argument("--cascade", type=Path, help="Replay the 20,000-child scenario with --rounds 1")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Python assertions must be enabled")
    report = json.loads((ROOT / "docs/benchmarks/volume-memory.json").read_bytes())
    cascades = []
    for count, name, path in [(20000, "index-cascade", args.cascade),
                              (50000, "index-cascade-50000", args.large)]:
        cascade = json.loads((ROOT / "docs/benchmarks" / (name + ".json")).read_bytes())
        expected = check(report, cascade, count=count)
        cascades.append(cascade)
        if path:
            run = json.loads(path.read_bytes())
            assert run["children"] == count and run["receipt"] == cascade["receipt"]
            assert run["reports"] == 7 and run["evidence"] == count + 3
            assert {k: v["sha256"] for k, v in run["measurements"].items()} == {
                k: v for k, v in expected.items() if isinstance(k, str)}
    check_tables((ROOT / "docs/VOLUME-MEMORY.md").read_text(encoding="utf-8"), report, cascades)
    if args.replay:
        observed = {k:v["sha256"] for k,v in sections(json.loads(args.replay.read_bytes()))}
        assert {k:v for k, v in expected.items() if isinstance(k, tuple)} == observed
    print("Window, SQLite and cascade evidence: source digests, run order, medians and published tables verified.")
