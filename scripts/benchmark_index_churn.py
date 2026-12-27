"""Check consecutive MFDI1 edits against hashlib, complete imports and optional directory scans.

Default: 100,000 metadata entries, only the twelve working files materialized.
For a small all-files check covering a tree height change, use --entries 257 --rounds 6 --all-files.
"""
import argparse
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import tempfile
import time

from test_native import digest, encoded_state, reference

if not __debug__:
    raise RuntimeError("Run without -O or PYTHONOPTIMIZE")


def name(slot, generation):
    return f"{slot // 1000:03}/{slot:06}-{generation:03}.csv"


def row(slot, generation):
    return f"id,stock\n{slot:06},{generation:03}\n".encode()


def suffix_pages(count, first):
    """After the first renamed slot the suffix moves by one, changing every remaining page."""
    pages = 0
    while count > 1:
        count = (count + 15) // 16
        first //= 16
        pages += count - first
    return pages


def stage(data, entries, active, start, step, receipt):
    """Keep the same index throughout. Move a suffix left, then right, by one entry."""
    rename, replace, modify, extra = range(start, start + 4)
    deleted = [replace, extra] if step % 2 else [replace]
    inserted = [replace] if step % 2 else [replace, extra]
    removed = [active.pop(i) for i in deleted]
    for path in removed:
        (data / path).unlink()
        del entries[path]

    old, new = active[rename], name(rename, step)
    (data / old).rename(data / new)
    entries[new] = entries.pop(old)
    active[rename] = new
    for slot in inserted:
        active[slot] = name(slot, step)
    for slot in [*inserted, modify]:
        content = row(slot, step)
        entries[active[slot]] = digest(content)
        (data / active[slot]).write_bytes(content)
    return dict(base=receipt, remove=removed, rename=[[old, new]],
                add=[[active[i], entries[active[i]]] for i in inserted],
                files=[[active[modify], entries[active[modify]]]])


def run(root, binary, count, rounds, all_files):
    data, cache, inventory = root / "data", root / "cache", root / "inventory"
    data.mkdir()
    env = {**os.environ, "PATH": ""}

    def call(action, *args, status=0):
        command = [binary, "shards", action, data, *args]
        begin = time.perf_counter_ns()
        proc = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=600)
        elapsed = round((time.perf_counter_ns() - begin) / 1e6, 3)
        assert proc.returncode == status, (command, status, proc.returncode,
                                           proc.stderr[:500], proc.stdout[:500])
        result = json.loads(proc.stderr if status else proc.stdout)
        assert result["ok"] is (not status), result
        if status:
            assert not proc.stdout and not result["complete"] and result["message"]
        return result, elapsed

    starts = {"front": 0, "middle": count // 2 - 2, "tail": count - 4}
    active = {i: name(i, 0) for start in starts.values() for i in range(start, start + 4)}
    entries = {name(i, 0): digest(row(i, 0)) for i in range(count)}
    for i in range(count) if all_files else active:
        path = data / name(i, 0)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(row(i, 0))

    def snapshot(revision):
        tree, token = reference(entries, revision)
        inventory.write_bytes(encoded_state(entries, revision))
        return dict(root=tree, receipt=token, revision=revision, count=len(entries))

    def check(report, expected):
        for key, value in expected.items():
            assert report[key] == value, (key, report, expected)

    def reject(plan, committed, probe):
        # Uncommitted tail pages are permitted. Neither 4 KiB commit slot may change.
        with cache.open("rb") as stream:
            before = stream.read(8192)
        (root / "edits").write_text(json.dumps(plan), encoding="utf-8")
        call("edit-index", cache, "--trusted-changes", "edits", status=2)
        with cache.open("rb") as stream:
            assert stream.read(8192) == before
        # Read the old revision back via an unaffected file in a different group.
        (root / "probe").write_text(json.dumps([probe]), encoding="utf-8")
        seen, _ = call("verify-index", cache, "--expect", committed["receipt"], "--paths", "probe")
        check(seen, committed)
        assert seen["checkedFiles"] == 1

    initial = snapshot(1)
    info, init_ms = call("index", inventory, "--expect", initial["receipt"], "--out", cache)
    check(info, initial)
    committed_bytes = info["index"]["committedBytes"]
    assert info["index"]["pagesWritten"] == suffix_pages(count, 0)
    output = dict(binary_sha256=digest(binary.read_bytes()), script_sha256=digest(Path(__file__).read_bytes()),
                  version=subprocess.check_output([binary, "--version"], env=env).decode().strip(),
                  system=platform.system(), machine=platform.machine(), kernel=platform.release(),
                  python=platform.python_version(), entries=count, rounds=rounds,
                  all_files=all_files, initial_files_on_disk=count if all_files else len(active),
                  initial=initial, initial_index_ms=init_ms, initial_index_bytes=committed_bytes, samples=[],
                  timing="Fresh process wall ms. Input generation and cross-checks excluded. OS caches retained.",
                  baseline="index imports the complete portable metadata at the same revision; build scans all files at revision 1 only in --all-files mode.")
    current = initial
    for step in range(1, rounds + 1):
        position = list(starts)[((step - 1) // 2) % 3]
        start = starts[position]
        plan = stage(data, entries, active, start, step, current["receipt"])
        expected = snapshot(step + 1)
        assert len(entries) == count - step % 2
        probe = next(path for slot, path in active.items() if slot not in range(start, start + 4))
        reject({**plan, "files": [[plan["files"][0][0], "0" * 64]]}, current, probe)
        (root / "edits").write_text(json.dumps(plan), encoding="utf-8")
        fresh = root / "fresh"
        order = ["edit-index", "index"] if step % 2 else ["index", "edit-index"]
        sample = dict(**expected, position=position, plan=plan, order=order,
                      files_on_disk=len(entries) if all_files else len(active))
        for action in order:
            if action == "index":
                report, ms = call(action, inventory, "--expect", expected["receipt"], "--out", fresh)
                assert report["checkedFiles"] == 0
                fresh.unlink()
            else:
                report, ms = call(action, cache, "--trusted-changes", "edits")
                assert report["coverage"] == "selected" and report["changedFiles"] == 5, report
                assert report["checkedFiles"] == len(plan["add"]) + 2, report
            check(report, expected)
            io = report["index"]
            first = 0 if action == "index" else start
            assert io["pagesWritten"] == suffix_pages(len(entries), first), (position, first, report)
            assert io["portableBytes"] == inventory.stat().st_size
            if action == "edit-index":
                assert io["bytesWritten"] == io["committedBytes"] - committed_bytes + 4096
                committed_bytes = io["committedBytes"]
            sample[action] = dict(ms=ms, checked_files=report["checkedFiles"], **io)
        reject(plan, expected, probe)  # replay with the stale base
        exported = root / "exported"
        report, _ = call("export-index", cache, "--expect", expected["receipt"], "--out", exported)
        check(report, expected)
        assert exported.read_bytes() == inventory.read_bytes()
        exported.unlink()
        if all_files:
            built = root / "built"
            report, ms = call("build", built)
            # Build always starts a new history. Compare its own revision-1 receipt as well.
            check(report, {**expected, "receipt": reference(entries, 1)[1], "revision": 1})
            assert report["coverage"] == "full" and report["checkedFiles"] == len(entries)
            assert built.read_bytes() == encoded_state(entries, 1)
            built.unlink()
            sample["build"] = dict(ms=ms, checked_files=report["checkedFiles"])
        current = expected
        output["samples"].append(sample)

    summary = {}
    for position in starts:
        samples = [s for s in output["samples"] if s["position"] == position]
        if samples:
            summary[position] = {action: {key: round(median(s[action][key] for s in samples), 3)
                                          for key in ("ms", "pagesRead", "pagesWritten") if key in samples[0][action]}
                                 for action in ("edit-index", "index", "build") if action in samples[0]}
    output.update(ok=True, final=current, medians=summary, full_imports=rounds, full_exports=rounds,
                  directory_builds=rounds if all_files else 0, rejected_bad_digest=rounds, rejected_replay=rounds)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--entries", type=int, default=100000)
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--all-files", action="store_true", help="Create all files and scan the full directory every round")
    args = parser.parse_args()
    if not 12 <= args.entries <= 100000 or not 1 <= args.rounds <= 100:
        parser.error("Use 12 to 100000 entries and 1 to 100 rounds")
    with tempfile.TemporaryDirectory(prefix="mf-churn-") as directory:
        print(json.dumps(run(Path(directory), args.binary.resolve(), args.entries, args.rounds, args.all_files),
                         sort_keys=True, indent=2))
