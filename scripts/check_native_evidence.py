"""Recompute the native comparison from frozen measurements and 0.39 contracts."""
import argparse
import copy
import json
from pathlib import Path

from benchmark_same_task import TOOLS, PINS
from check_lookup_evidence import medians, require, BENCH

DOC = BENCH.parent / "NATIVE-LOOKUP.md"


def load(name):
    return json.loads((BENCH / name).read_text(encoding="utf-8"))


def tables(peers, memory):
    old = load("same-task-0.39.0.json")
    old_memory = load("lookup-memory-0.39.0.json")
    hosts = memory["builds"]
    require(hosts["native"]["executable_sha256"] == peers["native_sha256"] and
            hosts["candidate"]["api_sha256"] == peers["api_sha256"], "different builds")
    require(peers["packages"] == PINS and list(peers["cases"]) == list(old["cases"]), "peer drift")
    require(peers["repeats"] == 5, "expected five different starting positions")
    labels = [*TOOLS, "native"]
    peer_rows = []
    for i, (name, data) in enumerate(peers["cases"].items()):
        expected = copy.deepcopy(old["cases"][name]["contract"])
        expected["verified_sha256"]["native"] = expected["expected_sha256"]
        require(data["contract"] == expected, "changed inputs or wrong rows")
        require(len(data["rounds"]) == len(labels), "missing peer round")
        for j, samples in enumerate(data["rounds"]):
            start = (i + j) % len(labels)
            require([s["tool"] for s in samples] == labels[start:] + labels[:start], "peer order")
        m = medians(sum(data["rounds"], []), labels, repeats=5)
        require(m == data["medians"], "wrong peer median")
        peers_order = ["native", *TOOLS]
        peer_rows.append(f"| {expected['order_rows']:,} | {expected['orphan_rows']:,} | " +
                         " | ".join(f"{m[n]['wall_ms']:.3f} / {m[n]['peak_rss_mib']:.3f}" for n in peers_order) + " |")
    rows = []
    require(len(memory["cases"]) == len(old_memory["cases"]), "missing scale")
    for sample, prior in zip(memory["cases"], old_memory["cases"]):
        require(all(sample[k] == prior[k] for k in prior if k not in ("samples", "medians")), "lookup contract changed")
        require([s["tool"] for s in sample["samples"]] == ["native", "candidate", "candidate", "native"] * 2,
                "execution order changed")
        m = medians(sample["samples"], ["native", "candidate"])
        require(m == sample["medians"], "wrong lookup median")
        node, native = m["candidate"], m["native"]
        rows.append(f"| {sample['shape']} | {sample['master']:,} | {sample['detail']:,} | {sample['max_examples']:,} | "
                    f"{node['peak_rss_mib']:.3f} | {native['peak_rss_mib']:.3f} | "
                    f"{1-native['peak_rss_mib']/node['peak_rss_mib']:.1%} | "
                    f"{node['wall_ms']:.3f} → {native['wall_ms']:.3f} |")
    return "\n".join(peer_rows), "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true")
    args = parser.parse_args()
    peers = load("same-task-0.40.0.json")
    memory = load("native-lookup-0.40.0.json")
    blocks = tables(peers, memory)
    if args.render:
        print(*blocks, sep="\n\n")
        return
    require(all(block in DOC.read_text(encoding="utf-8") for block in blocks), "document drift")
    for mutate in (lambda p, m: p["cases"]["100000-orphans"]["contract"]["verified_sha256"].pop("native"),
                   lambda p, m: m["cases"][3]["samples"].pop(),
                   lambda p, m: m["cases"][2]["medians"]["native"].update(peak_rss_mib=1)):
        p, m = copy.deepcopy(peers), copy.deepcopy(memory)
        mutate(p, m)
        try:
            tables(p, m)
        except ValueError:
            continue
        raise ValueError("tampered native results accepted")
    print("Verified native inputs, digests, output, medians, five-way rotation and three mutations.")


if __name__ == "__main__":
    main()
