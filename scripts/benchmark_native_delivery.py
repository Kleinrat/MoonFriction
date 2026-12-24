"""Compare two standalone binaries on the same files and check both state revisions byte for byte."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile

from benchmark_native import measure
from public_watch import check
from test_native import reference


def run(before, after, count, size, rounds):
    programs = {"before": before, "after": after}
    result = dict(machine=platform.machine(), system=platform.system(), kernel=platform.release(),
                  files=count, bytes_per_file=size, rounds=rounds,
                  mode="rotated order, fresh process per command, filesystem cache not flushed",
                  executables={}, states={}, measurements={})
    for label, exe in programs.items():
        identity = subprocess.check_output([exe, "--version"], text=True).strip()
        result["executables"][label] = dict(version=identity, sha256=sha256(exe.read_bytes()).hexdigest())
    with tempfile.TemporaryDirectory(prefix="mf-delivery-") as work:
        root = Path(work)
        folder = root / "data"
        folder.mkdir()
        names = [f"set-{i//1000}/{i:010d}.csv" for i in range(count)]

        def content(i, revision):
            row = f"id,stock\n{i:010d},{revision}\n".encode()
            return (row * ((size + len(row) - 1)//len(row)))[:size]

        original = {}
        for i, name in enumerate(names):
            path = folder / name
            if i % 1000 == 0:
                path.parent.mkdir()
            data = content(i, 1)
            path.write_bytes(data)
            original[name] = sha256(data).hexdigest()

        changed = {count*i//10 for i in range(10)}
        changes = {names[i]: sha256(content(i, 2)).hexdigest() for i in sorted(changed)}
        revised = {**original, **changes}
        states = {}
        for revision, values in enumerate([original, revised], 1):
            items = sorted(values.items(), key=lambda pair: pair[0].encode())
            wire = dict(format="MFD1-json-v1", revision=revision, files=items)
            encoded = (json.dumps(wire, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
            digest, token = reference(values, revision)
            states[revision] = encoded
            result["states"][str(revision)] = dict(root=digest, receipt=token, bytes=len(encoded),
                                                   sha256=sha256(encoded).hexdigest())
        advice = dict(base=result["states"]["1"]["receipt"], files=list(changes.items()))
        (root / "edits").write_text(json.dumps(advice), encoding="utf-8")
        (root / "selection").write_text(json.dumps(list(changes)), encoding="utf-8")
        expected = {}

        def exercise(step, command, revision, extra, target=None):
            key = result["states"][str(revision)]
            limited = step in ("update", "selected")
            checked = len(changes) if limited else count
            samples = result["measurements"].setdefault(step, {})
            for label in order:
                state, *options = extra
                if command == "verify":
                    options = ["--expect", key["receipt"], *options]
                argv = [programs[label], "shards", command, "data", state, *options]
                report, usage = measure(argv, root, 0)
                check(report == expected.setdefault(step, report), f"different {step} reports")
                check(report["ok"] and report["revision"] == revision and report["count"] == count
                      and report["action"] == command and report["format"] == "MFD1"
                      and report["receipt"] == key["receipt"] and report["root"] == key["root"]
                      and report["coverage"] == ("selected" if limited else "full")
                      and report["changedFiles"] == (10 if step == "update" else 0)
                      and report["checkedFiles"] == checked and report["checkedBytes"] == size*checked,
                      f"unexpected {step} response")
                if target:
                    path = root / target
                    check(path.read_bytes() == states[revision], f"noncanonical {target}")
                    path.unlink()
                samples.setdefault(label, []).append(usage)

        # Use the independent serialization as input for every update and verification.
        (root / "base").write_bytes(states[1])
        (root / "next").write_bytes(states[2])
        for run_id in range(rounds):
            order = list(programs) if run_id % 2 == 0 else list(reversed(programs))
            if run_id:
                for i in changed:
                    (folder / names[i]).write_bytes(content(i, 1))
            exercise("build", "build", 1, ["out"], "out")
            for i in changed:
                (folder / names[i]).write_bytes(content(i, 2))
            exercise("update", "update", 2, ["base", "--trusted-changes", "edits", "--out", "out"], "out")
            exercise("selected", "verify", 2, ["next", "--paths", "selection"])
            exercise("full", "verify", 2, ["next"])
            check((root / "base").read_bytes() == states[1] and (root / "next").read_bytes() == states[2],
                  "modified a prior state")
    result["medians"] = {
        step: {label: {metric: round(statistics.median(s[metric] for s in series), 3)
                       for metric in ("ms", "rss_mib")} for label, series in programs.items()}
        for step, programs in result["measurements"].items()
    }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--files", type=int, default=1024)
    parser.add_argument("--size", type=int, default=22)
    parser.add_argument("--rounds", type=int, default=2)
    config = parser.parse_args()
    if not hasattr(os, "wait4") or not 10 <= config.files <= 100000 or not 22 <= config.size <= 8388608:
        parser.error("macOS/Linux, 10..100000 files, 22..8388608 bytes each")
    if not 1 <= config.rounds <= 20 or config.files * config.size > 1024**3:
        parser.error("use 1..20 rounds and at most 1 GiB of input")
    print(json.dumps(run(config.before.resolve(), config.after.resolve(), config.files, config.size,
                         config.rounds), indent=2))
