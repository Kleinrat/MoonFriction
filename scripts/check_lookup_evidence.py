"""Verify published tables from individual measurements and reproducible inputs."""
import argparse
import copy
import json
import math
import statistics
import tempfile
from pathlib import Path

from benchmark_lookup_memory import SCENARIOS
from benchmark_same_task import ROOT, TOOLS, PINS, digest, fixture, oracle
from benchmark_lookup_memory import sha

BENCH = ROOT / "docs/benchmarks"
DOC = ROOT / "docs/SAME-TASK.md"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def medians(samples, names, repeats=4):
    result = {}
    for tool in names:
        chosen = [s for s in samples if s["tool"] == tool]
        require(len(chosen) == repeats, "unexpected number of fresh processes per tool")
        result[tool] = {}
        for key in ("wall_ms", "peak_rss_mib"):
            values = [s[key] for s in chosen]
            require(all(math.isfinite(v) and v > 0 for v in values), "invalid measurement")
            result[tool][key] = round(statistics.median(values), 3)
    return result


def tables(memory, peers, prior):
    builds = memory["builds"]
    require(peers["packages"] == PINS and peers["repeats"] == 4, "changed peer versions or rounds")
    for name, run in [("candidate", peers), ("baseline", prior)]:
        require((builds[name]["api_sha256"], builds[name]["version"]) ==
                (run["api_sha256"], run["moonfriction"]), "different compiled API")
    order = list(TOOLS)
    rows = []
    contracts = {}
    require(list(peers["cases"]) == list(prior["cases"]), "missing peer case")
    for i, (label, case) in enumerate(peers["cases"].items()):
        c = case["contract"]
        require(c == prior["cases"][label]["contract"], "changed input or reference answer")
        n = c["order_rows"]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            fixture(directory, n, c["seed"], label.endswith("orphans"))
            expected = oracle(directory, n)
            require(c["input_sha256"] == {p.name: sha(p) for p in directory.iterdir()}, "input drift")
            require(c["verified_sha256"] == dict.fromkeys(order, digest(expected)), "answer drift")
            require(c["orphan_rows"] == len(expected) and c["catalog_rows"] == n // 4, "wrong counts")
        rounds = case["rounds"]
        require(len(rounds) == 4, "missing round")
        for j, group in enumerate(rounds):
            start = (i + j) % len(order)
            require([s["tool"] for s in group] == order[start:] + order[:start], "peer order")
        m = medians(sum(rounds, []), order)
        require(case["medians"] == m, "peer median differs")
        rows.append(f"| {n//4:,} | {n:,} | {len(expected):,} | " +
                    " | ".join(f"{m[t]['wall_ms']:.3f} / {m[t]['peak_rss_mib']:.3f}" for t in order) + " |")
        contracts[label] = c
    require(len(memory["cases"]) == len(SCENARIOS), "missing memory scenario")
    matrix = []
    for case, spec in zip(memory["cases"], SCENARIOS):
        n, label, master, limit = spec
        require((case["detail"], case["shape"], case["master"], case["max_examples"]) == spec, "case changed")
        missing = dict(burst=n * 9 // 10, orphans=n // 100).get(label, 0)
        require(case["missing"] == missing and case["exit"] == int(missing > 0), "count drift")
        if label in ("clean", "orphans"):
            inputs = contracts[f"{n}-{label}"]["input_sha256"]
            require(case["input_sha256"] == {k:v for k,v in inputs.items() if k.endswith(".csv")}, "different CSV")
        samples = case["samples"]
        require([s["tool"] for s in samples] == ["baseline", "candidate", "candidate", "baseline"] * 2,
                "missing or reordered run")
        m = medians(samples, ["baseline", "candidate"])
        require(m == case["medians"], "memory median differs")
        old, new = (m[t]["peak_rss_mib"] for t in ("baseline", "candidate"))
        matrix.append(f"| {label} | {master:,} | {n:,} | {missing:,} | {limit:,} | "
                      f"{old:.3f} | {new:.3f} | {(1-new/old):.1%} | "
                      f"{m['baseline']['wall_ms']:.3f} → {m['candidate']['wall_ms']:.3f} |")
    return "\n".join(rows), "\n".join(matrix)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--replay", type=Path, help="new memory benchmark to compare with frozen contracts")
    args = parser.parse_args()
    def load(name):
        return json.loads((BENCH / name).read_text(encoding="utf-8"))
    memory = load("lookup-memory-0.39.0.json")
    peers = load("same-task-0.39.0.json")
    prior = load("same-task-0.38.0.json")
    blocks = tables(memory, peers, prior)
    if args.render:
        print(*blocks, sep="\n\n")
        return
    require(all(block in DOC.read_text(encoding="utf-8") for block in blocks), "published table drift")
    if args.replay:
        fresh = json.loads(args.replay.read_text(encoding="utf-8"))
        def contracts(data):
            return [{k: v for k, v in case.items() if k not in ("medians", "samples")} for case in data["cases"]]
        require(contracts(memory) == contracts(fresh), "changed inputs, output bytes, exits or heap guards")
    for mutate in [lambda m: m["cases"][1].update(missing=999),
                   lambda m: m["cases"][0]["samples"].pop(),
                   lambda m: m["cases"][1]["input_sha256"].update({"catalog.csv": "wrong"})]:
        bad = copy.deepcopy(memory)
        mutate(bad)
        try:
            tables(bad, peers, prior)
        except ValueError:
            continue
        raise RuntimeError("tampered record accepted")
    print("Verified both tables, contracts and execution order. Rejected three altered records.")


if __name__ == "__main__":
    main()
