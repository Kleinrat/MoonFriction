"""Offline differential and independent checks for disk-backed CSV monitoring."""
from collections import Counter
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from test_csv_monitor import ROOT, number_plan, run


def save(path, plan):
    path.write_text(json.dumps(plan), encoding="utf-8")


def disk(path, code, *options):
    spill = path.parent / "临时 spill"
    spill.mkdir(exist_ok=True)
    report = run(path, code, "--external", "--memory-mib", 1, "--temp-dir", spill, *options)
    assert not list(spill.iterdir()), "external monitor left scratch files"
    return report


def same(actual, expected, fields):
    for field in fields:
        assert actual[field] == expected[field], (field, actual[field], expected[field])


def samples(actual, expected, fields=()):
    def token(item):
        if fields:
            item = {k: item[k] for k in fields}
        return json.dumps(item, sort_keys=True)
    assert len(actual) == min(50, len(expected)), (len(actual), len(expected))
    extra = Counter(map(token, actual)) - Counter(map(token, expected))
    assert not extra, extra


def evidence(record, name):
    return record["volume"]["drops"] if name == "volume_drops" else record[name]


def compare(path, code, *options):
    ram = run(path, code)
    ext = disk(path, code, *options)
    assert ext["mode"] == "external"
    same(ext, ram, ("history_sha256", "flagged_deliveries", "deliveries", "open_periods"))
    assert len(ext["timeline"]) == ram["deliveries"]
    for row, ref in zip(ext["timeline"], ram["timeline"]):
        same(row, ref, ("delivery", "period", "baseline", "input_sha256", "status",
                        "ok", "rows", "active_count"))
        same(row["volume"], ref["volume"], ("ready", "history_size"))
        assert row["volume"].get("total") == ref["volume"].get("total")
        assert row["counts"]["affected"] == len(ref["affected"])
        assert row["counts"]["affected_pairs"] == sum(len(r["affected"]) for r in ref["affected"])
        samples([r["root"] for r in row["affected"]], [r["root"] for r in ref["affected"]],
                ("table", "key", "old_lines"))
        for name, fields in (
                ("opened", ()), ("resolved", ()), ("recurring", ("issue", "previous")),
                ("missing", ("group", "key", "old_lines", "reason")),
                ("missing_sequences", ("group", "first_key", "last_key", "count")),
                ("unverified_missing_keys", ()), ("unverified_references", ("watch", "reason")),
                ("volume_drops", ("group", "median", "mad", "observed", "drop", "alert"))):
            count = len(evidence(ref, name))
            assert row["counts"][name] == count, (row["delivery"], name, row["counts"], count)
            samples(evidence(row, name), evidence(ref, name), fields)
            if count > 50:
                assert row["examples_truncated"]
        assert len(row["tables"]) == len(ref["tables"])
        for table, old in zip(row["tables"], ref["tables"]):
            same(table, old, ("table", "old_rows", "new_rows", "added", "removed", "retained",
                              "direct_affected_rows", "potential_affected_rows"))
            assert table.get("conflict_count", len(old["conflicts"])) == len(old["conflicts"])
            samples(table["conflicts"], old["conflicts"], ("key", "old_lines", "new_lines"))
        assert len(row["relationships"]) == len(ref["relationships"])
        for rel, old in zip(row["relationships"], ref["relationships"]):
            same(rel, old, ("relationship", "current_matched_links", "excluded_conflicted_links"))
            assert rel.get("unresolved_count", len(old["findings"])) == len(old["findings"])
            samples(rel["findings"], old["findings"], ("key", "new_status", "reason"))
    return ext


def ledger(path, config):
    work = path.parent
    log = work / "receipts"
    frames = config["snapshots"]
    # Start in RAM, append on disk, then verify in both directions.
    save(path, dict(config, snapshots=frames[:4]))
    pin = run(path, 1, "--history", log)["history_sha256"]
    save(path, config)
    report = compare(path, 0, "--history", log, "--expect-history", pin)
    alert = report["timeline"][3]
    assert alert["active_count"] == 6 and not alert["examples_truncated"]
    assert {tuple(x["old_lines"]) for x in alert["missing"]} == {(3, 4), (5, 5)}
    assert sorted(a["hops"] for r in alert["affected"] for a in r["affected"]) == [1, 1, 2, 2]
    files = sorted(log.glob("delivery-*.json"))
    stamps = [file.read_bytes() for file in files]
    assert len(files) == len(frames)
    prior = None
    for frame, data in zip(frames, stamps):
        receipt = json.loads(data)
        assert receipt["frame"] == frame and receipt["previous"] == prior
        assert receipt["input_sha256"] == [
            sha256((work / frame["files"][t["name"]]).read_bytes()).hexdigest()
            for t in config["tables"]]
        prior = sha256(data).hexdigest()
    assert prior == report["history_sha256"]
    verify = ("--history", log, "--expect-history", prior)
    assert run(path, 0, *verify)["history_sha256"] == prior
    strict = disk(path, 1, "--fail-on-history", *verify)
    assert strict["flagged_deliveries"] == 3 and not strict["open_periods"]
    assert strict["fail_on_history"] and strict["history_sha256"] == prior
    for replay, first in zip(strict["timeline"], report["timeline"]):
        same(replay, first, ("delivery", "status", "active_count", "counts"))
    disk(path, 2, "--history", log, "--expect-history", "f"*64)
    disk(path, 2, "--expect-history", prior)
    source = work / "complete.csv"
    original = source.read_bytes()
    source.write_bytes(original.replace(b"other", b"another"))
    assert "History mismatch" in disk(path, 2, "--history", log)["message"]
    source.write_bytes(original)
    save(path, dict(config, snapshots=frames[:-1]))
    disk(path, 2, "--history", log)
    assert [p.read_bytes() for p in sorted(log.glob("delivery-*.json"))] == stamps


def guardrails(path, config):
    frame = config["snapshots"][0]
    save(path, dict(config, snapshots=[frame]))
    for options in (("--external", "--memory-mib", "0"), ("--external", "--external"),
                    ("--external", "--temp-dir", path), ("--memory-mib", "1")):
        run(path, 2, *options)
    files = frame["files"]
    shutil.copyfile(path.parent / "complete.csv", path.parent.parent / "complete.csv")
    for change in (dict(revision=1), dict(files=dict(files, products="../complete.csv"))):
        save(path, dict(config, snapshots=[dict(frame, **change)]))
        disk(path, 2)
    broken = path.parent / "broken.csv"
    bad = dict(frame, revision=1, files=dict(files, products=broken.name))
    save(path, dict(config, snapshots=[frame, bad]))
    log = path.parent / "invalid-history"
    for data in (b"region,id\nnorth,\xff\n", b"region,id\nnorth\n", b"region,id\n,1\n",
                 b"region,id\nnorth,\"oops", b"region,id\nnorth," + b"x"*70000 + b"\n"):
        broken.write_bytes(data)
        disk(path, 2, "--history", log)
        assert not list(log.glob("delivery-*.json"))
    if os.name == "posix" and hasattr(os, "mkfifo"):
        # Opening a FIFO for reading without a writer blocks before fstat.
        pipe = path.parent / "pipe.csv"
        os.mkfifo(pipe)
        save(path, dict(config, snapshots=[dict(frame, files=dict(files, products=pipe.name))]))
        spill = path.parent / "临时 spill"
        proc = subprocess.run(
            ["node", str(ROOT / "scripts/cli.mjs"), "csv", "monitor", str(path),
             "--external", "--memory-mib", "1", "--temp-dir", str(spill)],
            capture_output=True, encoding="utf-8", timeout=5)
        assert proc.returncode == 2 and not json.loads(proc.stderr)["complete"], proc.stderr
        assert not list(spill.iterdir())


def revisions(path):
    values = [100, 105, 98, 103, 100, 76]
    days = [(min(i, 4), int(i == 5), count, "") for i, count in enumerate(values)]
    save(path, number_plan(path.parent, days))
    rows = compare(path, 1)["timeline"]
    assert rows[-2]["baseline"] == rows[-1]["baseline"] and len(rows[-1]["baseline"]) == 4
    same(rows[-1]["volume"]["total"], dict(median=101.5, mad=2.5, alert=True),
         ("median", "mad", "alert"))
    for cycle in ("weekday", "business"):
        days = [(7*i+d, 0, n, label) for i in range(4) for d, n, label in (
            (0, 10 if i < 3 else 1, "工作"), (1, 1, "短班"))]
        save(path, number_plan(path.parent, days, cycle))
        result = compare(path, 1)
        assert len(result["open_periods"]) == 1
        assert [r["status"] for r in result["timeline"][-2:]] == ["alert", "normal"]
        save(path, number_plan(path.parent, days + [(28, 0, 10, "工作")], cycle))
        assert compare(path, 0)["timeline"][-1]["status"] == "recovered"


def write(work, name, header, rows):
    with (work / name).open("w", newline="", encoding="utf-8-sig") as f:
        out = csv.writer(f)
        out.writerow(header)
        out.writerows(rows)


def sparse_groups(path):
    # These two composite groups collide if concatenated with commas. The first
    # is absent on day two. Its baseline must include a zero, giving MAD = 1.
    x, y = ("a,b", "c\0x"), ("a", "b,c\0x")
    days = [(min(i, 3), int(i == 4), 6, "") for i in range(5)]
    plan = number_plan(path.parent, days)
    plan.update(groups=["shop", "region"], mad_multiplier=2)
    for i, count in enumerate((6, 0, 5, 3, 2)):
        file = f"group-{i}.csv"
        write(path.parent, file, ["id", "shop", "region"],
              ((f"{i}-{j}", *(x if j < count else y)) for j in range(6)))
        plan["snapshots"][i]["files"]["daily"] = file
    save(path, plan)
    rows = compare(path, 1)["timeline"]
    assert rows[-2]["ok"] and rows[-1]["active_count"] == 1
    drop, = rows[-1]["volume"]["drops"]
    same(drop, dict(group=list(x), median=5, mad=1, observed=2), ("group", "median", "mad", "observed"))


def references(path, config):
    frames = []
    good = [(k, "north", "001") for k in "ABC"]
    broken = [(k, "north", "009") for k in "ABC"]
    masked = [("B", "north", ""), good[2], good[2]]
    write(path.parent, "ambiguous.csv", ["region", "id"], [("north", "009")]*2)
    for i, rows in enumerate((good, broken, masked, broken, good, broken, broken)):
        file = f"orders-{i}.csv"
        write(path.parent, file, ["order", "region", "sku"], rows)
        frames.append(dict(date="2026-12-02" if i else "2026-12-01", revision=max(0, i-1),
                           files=dict(products="complete.csv", orders=file)))
    frames[-1]["files"]["products"] = "ambiguous.csv"
    save(path, dict(config, snapshots=frames))
    events = compare(path, 1)["timeline"]
    assert {item["watch"]["key"][0]: item["reason"] for item in events[2]["unverified_references"]} == {
        "A": "child_absent", "B": "empty", "C": "duplicate_child"}
    assert not events[2]["resolved"] and not events[3]["recurring"]
    assert events[4]["status"] == "recovered" and events[5]["counts"]["recurring"] == 3
    assert all(item["previous"] == events[3]["delivery"] for item in events[5]["recurring"])
    assert [item["reason"] for item in events[6]["unverified_references"]] == ["ambiguous"]*3


def bounded(path, config):
    groups = [f'北,"区"\n{i:03}' for i in range(73)]
    products = [(g, k) for g in groups for k in ("001", "002")]
    orders = [(g, g, "001") for g in groups]
    frames = []
    for i, (items, links) in enumerate(((products, orders), (products, orders), ([], orders),
                                        (products*2, []), (products, orders), ([], orders))):
        main, child = f"p{i}.csv", f"c{i}.csv"
        write(path.parent, main, ["region", "id"], items)
        write(path.parent, child, ["order", "region", "sku"], links)
        frames.append(dict(date=f"2026-12-{i+1:02}", revision=0, files=dict(products=main, orders=child)))
    save(path, dict(config, snapshots=frames, min_history=2))
    events = compare(path, 1)["timeline"]
    n = len(groups)
    assert events[2]["active_count"] == 4*n + 1  # two keys, one group and link each, plus total
    assert events[2]["counts"]["missing_sequences"] == n
    assert events[3]["counts"]["unverified_missing_keys"] == 2*n
    assert events[3]["counts"]["unverified_references"] == n
    assert events[4]["active_count"] == 0
    assert events[5]["counts"]["recurring"] == 4*n + 1 and not events[5]["opened"]


def high_cardinality(path):
    n = 100003
    plan = number_plan(path.parent, [(i, 0, 1, "") for i in range(3)])
    plan["min_history"] = 2
    for name, size in (("many.csv", n), ("fewer.csv", n-1)):
        write(path.parent, name, ["id", "shop"], ((i, f"s{i}") for i in range(size)))
    for i, frame in enumerate(plan["snapshots"]):
        frame["files"]["daily"] = "many.csv" if i < 2 else "fewer.csv"
    save(path, plan)
    row = disk(path, 1)["timeline"][-1]
    assert row["active_count"] == 2 and row["volume"]["total"]["median"] == n
    assert [drop["group"] for drop in row["volume"]["drops"]] == [[f"s{n-1}"]]


def oversized_csv(path):
    # Keep each record small but exceed the legacy whole-file budget.
    plan = number_plan(path.parent, [(i, 0, 512, None) for i in range(4)])
    source = path.parent / "512.csv"
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "shop", "note"])
        for i in range(512):
            writer.writerow([i, "north", 'a,"b"\n' + "x" * 32768])
    assert source.stat().st_size > 16 * 1024 * 1024
    save(path, plan)
    error = run(path, 2)
    assert "--external" in json.dumps(error), error
    report = disk(path, 0)
    assert [row["rows"] for row in report["timeline"]] == [512] * 4
    assert report["timeline"][-1]["status"] == "normal"


def check():
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp) / "复验 space"
        shutil.copytree(ROOT / "examples/csv-monitor", work)
        path = work / "plan.json"
        config = json.loads(path.read_bytes())
        ledger(path, config)
        guardrails(path, config)
        revisions(path)
        sparse_groups(path)
        pair = dict(config, tables=config["tables"][:2], relationships=config["relationships"][:1])
        references(path, pair)
        bounded(path, pair)
        high_cardinality(path)
        oversized_csv(path)
    print(json.dumps(dict(passed=True, groups=100003, differential=True,
                          over_16_mib=True, history_interop=True, recurrence=True, bounded_samples=True)))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required. Run without -O")
    check()
