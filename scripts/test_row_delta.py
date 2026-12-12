"""Exercise the row checkpoint through separate CLI processes and independent full replays."""
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import tempfile

from test_monitor_incremental import ROOT, number_plan, run, save


def compare(path, code, *options):
    expected = run(path, code)
    report = run(path, code, "--row-delta", "--state-dir", path.parent / "state", *options)
    delta = report.pop("incremental")["row_delta"]
    assert report == expected, [k for k in expected if expected[k] != report.get(k)]
    return delta["last"]


def verify_chain(root, fanout):
    path = root / "plan.json"
    child = root / "orders.csv"
    child.write_bytes(("order,sku\n" + "".join(f"{i},11\n" for i in range(fanout))).encode())
    (root / "items.csv").write_bytes(b"id,order\n123,0\n")
    plan = dict(tables=[dict(name="products", keys=["sku"]), dict(name="orders", keys=["order"]),
                        dict(name="items", keys=["id"])],
                relationships=[dict(parent="products", child="orders", references=["sku"]),
                               dict(parent="orders", child="items", references=["order"])],
                groups=["shop"], cycle="all", identity="stable", window=4, min_history=2, min_drop=1,
                mad_multiplier=3, snapshots=[])
    for i, key in enumerate(["11", "11", "11", "new", "11"]):
        f = root / f"day{i}.csv"
        with f.open("w", newline="", encoding="utf-8") as out:
            w = csv.writer(out)
            w.writerow(["sku", "shop", "note"])
            w.writerows((key if k == 11 else k, "north", 'a,\n"b"') for k in range(1234))
        plan["snapshots"].append(dict(date=f"2026-01-0{min(i, 3)+1}", revision=int(i == 4),
                                      files=dict(products=f.name, orders=child.name, items="items.csv")))
    save(path, plan, 3)
    compare(path, 0)
    save(path, plan, 4)
    if fanout > 8192:
        assert compare(path, 1)["reason"] == "large_component"
        return
    patch = root / "changes.json"
    cmd = ["node", str(ROOT / "scripts/cli.mjs"), "csv", "delta", "create",
           str(root / "day2.csv"), str(root / "day3.csv"), str(patch)]
    result = json.loads(subprocess.check_output(cmd))
    assert subprocess.run(cmd, capture_output=True).returncode == 2
    data = patch.read_bytes()
    pin = result["sha256"]
    assert hashlib.sha256(data).hexdigest() == pin and result["changed_rows"] == 1
    assert result["skipped_blocks"] >= 3
    options = ("--changes", patch, "--expect-changes")
    for bad, digest in [(data + b" ", pin), (data.replace(b'"11"', b'"bad"'), None),
                        (data.replace(result["after_sha256"].encode(), b"a" * 64), None)]:
        assert bad != data
        patch.write_bytes(bad)
        run(path, 2, "--row-delta", "--state-dir", root / "state", *options,
            digest or hashlib.sha256(bad).hexdigest())
    patch.write_bytes(data)
    last = compare(path, 1, *options, pin)
    assert last["mode"] == "producer" and last["checked_rows"] == 3, last
    assert last["reused_rows"] == 1233
    save(path, plan)
    compare(path, 0)
    run(path, 2, "--row-delta", "--state-dir", root / "state", *options, pin)
    assert compare(path, 0) is None
    (root / "bad.csv").write_bytes(b'sku,shop,note\n1,x,"not closed')
    plan["snapshots"].append(dict(date="2026-01-05", revision=0,
                                  files=dict(products="bad.csv", orders=child.name, items="items.csv")))
    save(path, plan)
    run(path, 2, "--row-delta", "--state-dir", root / "state")
    save(path, plan, 5)
    assert compare(path, 0) is None


def verify_cycle(root, length):
    plan = dict(tables=[dict(name="chain", keys=["id"])],
                relationships=[dict(parent="chain", child="chain", references=["parent"])],
                groups=["store"], cycle="all", identity="stable", window=4, min_history=2,
                min_drop=1, mad_multiplier=3, snapshots=[])
    path = root / "plan.json"
    for i in range(3):
        f = root / f"chain{i}.csv"
        with f.open("w", newline="", encoding="utf8") as out:
            w = csv.writer(out)
            w.writerow(["id", "parent", "store", "memo"])
            for j in range(length + 5):
                parent = (j + 1) % length if j < length else j
                w.writerow([j, parent, "west", i if j == 0 and i == 2 else 0])
        plan["snapshots"].append(dict(date=f"2026-02-0{i+1}", revision=0, files={"chain": f.name}))
    save(path, plan)
    result = compare(path, 0)
    if length > 200:
        assert result["reason"] == "deep_component"
    else:
        assert result["checked_rows"] == length and result["reused_rows"] == 5, result


def verify_shared_target(root):
    """One producer patch reaches an index already materialized by another lane."""
    path = root / "plan.json"
    plan = number_plan(root, [(0, 0, 12, "a"), (1, 0, 13, "b"), (2, 0, 13, "a"),
                             (3, 0, 13, "b")], cycle="business")
    save(path, plan, 2)
    compare(path, 0)
    patch = root / "delta.json"
    pin = json.loads(subprocess.check_output(
        ["node", str(ROOT / "scripts/cli.mjs"), "csv", "delta", "create",
         str(root / "12.csv"), str(root / "13.csv"), str(patch)]
    ))["sha256"]
    save(path, plan, 3)
    assert compare(path, 0, "--changes", patch, "--expect-changes", pin)["mode"] == "producer"
    save(path, plan)
    compare(path, 0)
    image, = (root / "state").glob("index-*.sqlite")
    conn = sqlite3.connect(image.as_uri() + "?mode=ro", uri=True)
    try:
        payload = json.loads(conn.execute("SELECT payload FROM checkpoint").fetchone()[0])
        active = {entry["tab"] for _, entry in payload["indexes"]["files"]}
        actual = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for prefix in ("s", "gs"):
            assert {n for n in actual if n.startswith(prefix) and n[len(prefix):].isdigit()} == {
                prefix + tab[1:] for tab in active
            }, (actual, active)
    finally:
        conn.close()


def stress():
    rng = random.Random(3521)
    series, replays = 0, 0
    for cycle, mode in [("all", "stable"), ("business", "stable"),
                        ("weekday", "rotating"), ("business", "rotating")]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            plan = dict(tables=[dict(name="main", keys=["region", "id"]), dict(name="orders", keys=["order"])],
                        relationships=[dict(parent="main", child="orders", references=["region", "sku"])],
                        groups=["grp"], cycle=cycle, identity=mode, window=3, min_history=2, min_drop=1,
                        mad_multiplier=1, snapshots=[])
            for i in range(50):
                day = str(date(2026, 1, 1) + timedelta(days=i))
                for rev in range(rng.choice([1, 1, 1, 2, 3])):
                    count = rng.choice([0, 5, 6, 6, 6, 6, 7, 7])
                    main = [("a", str(k), "north" if k % 2 else "south") for k in range(count)]
                    orders = [(str(k), "a", str(k)) for k in range(rng.choice([0, 4, 5, 5, 6]))]
                    if rng.random() < 0.07 and main:
                        main.append(main[-1])
                    if rng.random() < 0.07 and orders:
                        orders.append(orders[-1])
                    files = {}
                    for table, columns, rows in [("main", ["region", "id", "grp"], main),
                                                 ("orders", ["order", "region", "sku"], orders)]:
                        file = Path(tmp) / f"{day}-{rev}-{table}.csv"
                        with file.open("w", newline="", encoding="utf8") as out:
                            csv.writer(out).writerows([columns, *rows])
                        files[table] = file.name
                    frame = dict(date=day, revision=rev, files=files)
                    if cycle == "business":
                        frame["period"] = ["工作", "休息", "节日"][i % 3]
                    plan["snapshots"].append(frame)
            reused = 0
            for n in [*range(6, len(plan["snapshots"]), 7), len(plan["snapshots"])]:
                save(path, plan, n)
                ref = subprocess.run(["node", str(ROOT / "scripts/cli.mjs"), "csv", "monitor", str(path),
                                      "--external", "--memory-mib", "1"], capture_output=True, timeout=45)
                assert ref.returncode in (0, 1), ref.stderr
                expected = json.loads(ref.stdout)
                result = run(path, ref.returncode, "--row-delta", "--state-dir", Path(tmp) / "resume")
                meta = result.pop("incremental")
                assert meta["reused_deliveries"] == reused and meta["computed_deliveries"] == n - reused
                for i, (r, s) in enumerate(zip(result["timeline"], expected["timeline"])):
                    assert r == s, (cycle, mode, n, i, [k for k in r.keys() | s.keys() if r.get(k) != s.get(k)])
                assert result == expected, (cycle, mode, n)
                reused = n
                replays += 1
            print("parity", mode, cycle, reused)
            series += reused
    print(series, "deliveries,", replays, "restarts")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        verify_shared_target(Path(tmp))
    for length in (7, 300):
        with tempfile.TemporaryDirectory() as tmp:
            verify_cycle(Path(tmp), length)
    for size in (1, 8200):
        with tempfile.TemporaryDirectory() as tmp:
            verify_chain(Path(tmp), size)
    stress()
