"""Compare resumed CSV monitoring with a full replay from another process."""
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from test_csv_monitor import ROOT, number_plan


def save(path, plan, length=None):
    path.write_text(json.dumps(dict(plan, snapshots=plan["snapshots"][:length])), encoding="utf-8")


def run(path, code, *options, external=True, memory=1, preload=None):
    cmd = ["node"]
    if preload:
        cmd.extend(["--require", str(preload)])
    cmd.extend([str(ROOT / "scripts/cli.mjs"), "csv", "monitor", str(path)])
    with tempfile.TemporaryDirectory(dir=path.parent) as spill:
        if external:
            cmd.extend(["--external", "--memory-mib", str(memory), "--temp-dir", spill])
        proc = subprocess.run(cmd + list(map(str, options)), capture_output=True,
                              encoding="utf-8", timeout=45)
        assert proc.returncode == code, (cmd, options, code, proc.returncode,
                                         proc.stdout[:300], proc.stderr[:500])
        if code not in (0, 1):
            assert not proc.stdout, proc.stdout[:300]
        if preload:
            return
        assert not list(Path(spill).iterdir()), "monitor left temporary files"
    result = json.loads(proc.stderr if code == 2 else proc.stdout)
    assert result["complete"] == (code != 2) and result["ok"] == (code == 0)
    return result


def compare(path, code, reused, *options, indexed=None):
    strict = ["--fail-on-history"] if "--fail-on-history" in options else []
    expected = run(path, code, *strict)
    actual = run(path, code, "--state-dir", path.parent / "state", *options)
    meta = actual.pop("incremental")
    assert meta["reused_deliveries"] == reused, meta
    assert meta["computed_deliveries"] == expected["deliveries"] - reused, meta
    history = json.loads(path.read_bytes())["snapshots"][:reused]
    files = {name for frame in history for name in frame["files"].values()}
    assert meta["verified_history_files"] == len(files), meta
    if reused == expected["deliveries"]:
        assert meta["indexed_files"] == 0, meta
    if indexed is not None:
        assert meta["indexed_files"] == indexed, meta
    assert len(actual["timeline"]) == len(expected["timeline"]) == expected["deliveries"]
    for row, ref in zip(actual["timeline"], expected["timeline"]):
        assert row == ref, (row["delivery"], [k for k in row.keys() | ref.keys() if row.get(k) != ref.get(k)])
    assert actual == expected, (actual.keys(), expected.keys())
    return actual


def verify_receipts(path, report):
    def canonical(data):
        return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()

    policy = json.loads(path.read_bytes())
    snapshots = policy.pop("snapshots")
    receipts = sorted((path.parent / "history").glob("delivery-*.json"))
    assert len(receipts) == len(snapshots) == len(report["timeline"])
    prior = None
    for receipt, frame, row in zip(receipts, snapshots, report["timeline"]):
        hashes = [sha256((path.parent / frame["files"][table["name"]]).read_bytes()).hexdigest()
                  for table in policy["tables"]]
        assert row["input_sha256"] == hashes
        item = dict(format="moonfriction.history.v1", previous=prior, frame=frame,
                    input_sha256=hashes, policy_sha256=sha256(canonical(policy)).hexdigest())
        payload = receipt.read_bytes()
        assert payload == canonical(item) + b"\n"
        prior = sha256(payload).hexdigest()
    assert report["history_sha256"] == prior
    return prior


def deliveries(path, plan):
    history = ("--history", path.parent / "history")
    save(path, plan, 3)
    pin = verify_receipts(path, run(path, 0, *history))
    (path.parent / "state").mkdir()
    reused = 0
    # Three base files and one truncated version are new on the first run.
    # Later repairs reuse existing indexes even when they add a delivery.
    for length, code, indexed in [(4, 1, 4), (5, 1, 1), (6, 0, 0), (8, 1, 1), (9, 1, 0), (9, 0, 0)]:
        save(path, plan, length)
        # A strict verdict of 1 on a corrected delivery still commits it.
        strict = ["--fail-on-history"] if reused == 8 else []
        report = compare(path, code, reused, *history, "--expect-history", pin, *strict, indexed=indexed)
        pin = verify_receipts(path, report)
        reused = length
    rows = report["timeline"]
    assert [row["status"] for row in rows[3:]] == [
        "alert", "partial_recovery", "recovered", "normal", "recurring", "recovered"]
    assert rows[3]["counts"]["affected_pairs"] == 4
    assert [row["active_count"] for row in rows[3:6]] == [6, 4, 0]
    assert {r["previous"] for r in rows[7]["recurring"]} == {"2026-12-04#0", "2026-12-04#1"}
    save(path, dict(reversed(list(plan.items()))))
    strict = compare(path, 1, 9, "--fail-on-history", *history, "--expect-history", pin)
    assert strict["flagged_deliveries"] == 3 and not strict["open_periods"]
    assert verify_receipts(path, strict) == pin
    assert compare(path, 0, 9) == report


def guardrails(path, plan):
    work = path.parent
    state, history = work / "state", work / "history"
    opts = ("--state-dir", state)
    for flags in [("--state-dir",), (*opts, *opts), ("--state-dir", path)]:
        run(path, 2, *flags)
    run(path, 2, *opts, external=False)
    overlap = work / "overlap"
    for target in (overlap, overlap / "nested" / "history"):
        run(path, 2, "--state-dir", overlap, "--history", target)
        assert not list(target.glob("delivery-*.json"))
    if os.name == "posix":
        overlap.mkdir(exist_ok=True)
        alias = work / "alias"
        alias.symlink_to(overlap, target_is_directory=True)
        run(path, 2, "--state-dir", overlap, "--history", alias / "new")
        assert not list(overlap.iterdir())
    state.mkdir(exist_ok=True)
    marker = state / "keep.txt"
    marker.write_bytes(b"unrelated directory")
    run(path, 2, *opts)
    assert list(state.iterdir()) == [marker] and marker.read_bytes() == b"unrelated directory"
    marker.unlink()

    # Give the oldest, expired delivery its own file, never needed as a peer.
    old = work / "old.csv"
    original = (work / "complete.csv").read_bytes()
    old.write_bytes(original)
    os.utime(old, (1700000000, 1700000000))
    frames = plan["snapshots"]
    frames[0]["files"]["products"] = old.name
    save(path, plan)
    run(path, 2, *opts, "--history", history, "--expect-history", "f" * 64)
    assert not list(history.glob("delivery-*.json"))
    report = compare(path, 0, 0, "--history", history)
    pin = verify_receipts(path, report)
    rows = report["timeline"]
    assert len(rows[-1]["baseline"]) == 4 and rows[0]["delivery"] not in rows[-1]["baseline"]
    run(path, 2, *opts, memory=2)
    run(path, 2, *opts, "--expect-history", pin)
    save(path, plan, 8)
    run(path, 2, *opts)
    save(path, dict(plan, min_drop=2))
    run(path, 2, *opts)
    frames[0]["files"]["products"] = "complete.csv"
    save(path, plan)
    run(path, 2, *opts)
    frames[0]["files"]["products"] = old.name
    save(path, plan)
    before = old.stat()
    changed = original.replace(b"other", b"OTHER")
    assert original != changed and len(original) == len(changed)
    old.write_bytes(changed)
    os.utime(old, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert old.stat().st_mtime_ns == before.st_mtime_ns
    run(path, 2, *opts)
    old.unlink()
    run(path, 2, *opts)
    old.write_bytes(original)
    # Check both a rejected revision and the last child table, without a ledger.
    for name in ("partial.csv", "parcels.csv"):
        source = work / name
        data = source.read_bytes()
        source.write_bytes(data + b"\n")
        run(path, 2, *opts)
        source.write_bytes(data)
    assert compare(path, 0, 9) == report

    # A corrupt saved index must not silently fall back to a fresh replay.
    copy = shutil.copytree(state, work / "corrupt")
    index = max((p for p in copy.rglob("*") if p.is_file()), key=lambda p: p.stat().st_size)
    data = index.read_bytes()
    index.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    run(path, 2, "--state-dir", copy)

    frames.extend([dict(date="2026-12-08", revision=0, files=frames[3]["files"]),
                   dict(date="2026-12-09", revision=0, files=dict(frames[1]["files"], products="last.csv"))])
    save(path, plan)
    last = work / "last.csv"
    last.write_bytes(original)
    ledger = ("--history", history, "--expect-history")
    run(path, 2, *opts, *ledger, "f" * 64)
    receipt = history / "delivery-0001.json"
    stamp = receipt.read_bytes()
    receipt.write_bytes(stamp + b" ")
    run(path, 2, *opts, *ledger, pin)
    assert receipt.read_bytes() == stamp + b" "
    receipt.write_bytes(stamp)
    for invalid in (b"region,id\nnorth,\xff\n", b"region,id\nnorth\n", b'region,id\nnorth,"oops'):
        last.write_bytes(invalid)
        run(path, 2, *opts, *ledger, pin)
    last.write_bytes(original)

    # A second writer must fail while the first holds its uncommitted work.
    # Then exit abruptly at this same I/O boundary and retry from the old state.
    hook = work / "interrupt.cjs"
    hook.write_text("""
const fs = require('node:fs/promises');
const open = fs.open;
fs.open = function(file, ...args) {
  if (typeof file === 'string' && require('node:path').basename(file) === 'last.csv') {
    const rival = require('node:child_process').spawnSync(process.execPath, process.argv.slice(1),
      {encoding:'utf8', timeout:15000});
    if (rival.status !== 2 || rival.stdout || JSON.parse(rival.stderr).complete !== false)
      throw Error('Unexpected concurrent append: ' + rival.status + ' ' + rival.stderr);
    process.exit(86);
  }
  return open(file, ...args);
};
require('node:module').syncBuiltinESMExports();
""", encoding="utf-8")
    run(path, 86, *opts, *ledger, pin, preload=hook)
    save(path, plan, 9)
    assert verify_receipts(path, report) == pin
    assert compare(path, 0, 9, *ledger, pin) == report
    save(path, plan)
    retry = compare(path, 0, 9, *ledger, pin)
    assert verify_receipts(path, retry) != pin
    assert retry["timeline"][-1]["status"] == "recovered"


def lanes(path, cycle):
    days = [(7 * i + offset, 0, size, name) for i, n in enumerate([100, 105, 98, 103, 100])
            for offset, size, name in ((0, 1, "短班"), (1, n, "工作"))]
    days.extend([(29, 1, 76, "工作"), (35, 0, 1, "短班"), (36, 0, 104, "工作"),
                 (42, 0, 1, "短班"), (43, 0, 106, "工作"), (49, 0, 0, "短班"),
                 (50, 0, 76, "工作"), (56, 0, 1, "短班"), (57, 0, 108, "工作")])
    plan = number_plan(path.parent, days, cycle)
    reused = 0
    for length, code in [(1, 0), (10, 0), (11, 1), (12, 1), (13, 0), (15, 0),
                         (16, 1), (17, 1), (18, 1), (19, 0)]:
        save(path, plan, length)
        result = compare(path, code, reused)
        if length == 12:
            assert len(result["open_periods"]) == 1 and result["timeline"][-1]["status"] == "normal"
        if length in (17, 18):
            assert len(result["open_periods"]) == 19 - length
        reused = length
    rows = result["timeline"]
    peers = [rows[i]["delivery"] for i in (1, 3, 5, 7)]
    assert rows[9]["baseline"] == rows[10]["baseline"] == rows[12]["baseline"] == peers
    assert rows[10]["volume"]["total"]["median"] == 101.5
    assert rows[10]["volume"]["total"]["mad"] == 2.5
    assert rows[12]["status"] == "recovered"
    assert rows[14]["baseline"] == peers[1:] + [rows[12]["delivery"]]
    # Both lanes lose the same group. Only the second has seen this issue before.
    assert [r["status"] for r in rows[15:]] == ["alert", "recurring", "recovered", "recovered"]
    assert {i["previous"] for i in rows[16]["recurring"]} == {rows[10]["delivery"]}


def many_issues(path, plan):
    # Recover and reopen identities beyond the 50 examples in each report.
    n = 67
    products = [(f'区,"{i}"\n北', "001") for i in range(n)]
    orders = [(i, *key) for i, key in enumerate(products)]
    frames = []
    for i, (items, refs) in enumerate([(products, orders), (products, orders), ([], orders),
                                       (products * 2, []), (products, orders), ([], orders)]):
        files = {}
        for table, header, rows in [("products", ["region", "id"], items),
                                    ("orders", ["order", "region", "sku"], refs)]:
            files[table] = f"{table}-{i}.csv"
            with (path.parent / files[table]).open("w", newline="", encoding="utf-8-sig") as stream:
                csv.writer(stream).writerows([header, *rows])
        frames.append(dict(date=f"2026-12-{i+1:02}", revision=0, files=files))
    config = dict(plan, tables=plan["tables"][:2], relationships=plan["relationships"][:1],
                  snapshots=frames, min_history=2)
    reused = 0
    for length, code in [(3, 1), (4, 1), (5, 0), (6, 1)]:
        save(path, config, length)
        rows = compare(path, code, reused)["timeline"]
        reused = length
    assert rows[2]["active_count"] == 3*n + 1 and rows[2]["examples_truncated"]
    assert rows[3]["counts"]["unverified_missing_keys"] == rows[3]["counts"]["unverified_references"] == n
    assert rows[4]["status"] == "recovered"
    assert rows[5]["counts"]["recurring"] == 3*n + 1 and not rows[5]["opened"]


def check():
    with tempfile.TemporaryDirectory() as tmp:
        for test in (deliveries, guardrails, many_issues):
            work = Path(tmp) / ("续跑 " + test.__name__)
            shutil.copytree(ROOT / "examples/csv-monitor", work)
            path = work / "plan.json"
            test(path, json.loads(path.read_bytes()))
        for cycle in ("business", "weekday"):
            work = Path(tmp) / cycle
            work.mkdir()
            lanes(work / "plan.json", cycle)
    print(json.dumps(dict(passed=True, full_replay_parity=True, receipts=True,
                          interrupted_retry=True, concurrent_writer_checked=True,
                          same_day_revision=True, recurring_issues=202)))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required. Run without -O")
    check()
