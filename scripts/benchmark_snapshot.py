"""Measure the same ten append batches using an incremental and a freshly rebuilt index."""
import argparse
import json
import platform
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--rows", type=int, default=100_000)
args = parser.parse_args()
if args.rows < 100:
    parser.error("at least 100 catalog rows required")


def timed(*arguments, errors=0):
    start = time.perf_counter()
    p = subprocess.run(["node", str(ROOT / "scripts/cli.mjs"), "index", *map(str, arguments)],
                       capture_output=True, text=True, timeout=180)
    ms = round((time.perf_counter() - start) * 1000, 2)
    report = json.loads(p.stdout or p.stderr)
    assert p.returncode == int(errors > 0) and report.get("error_count", 0) == errors, report
    return ms, report


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copytree(ROOT / "examples/shop", work / "shop")
    package = work / "shop/datapackage.json"
    catalog = work / "shop/products.csv"
    db = work / "incremental.sqlite"
    with catalog.open("w") as f:
        f.write("id,title\n")
        for i in range(args.rows):
            f.write(f"{i},product-{i}\n")
    initial, _ = timed("build", package, db, "products", "id")
    records = []
    for i in range(10):
        with catalog.open("a") as f:
            for j in range(100):
                sku = args.rows + 100*i + j
                f.write(f"{sku},new-{sku}\n")
        with (work / "shop/orders.csv").open("w") as f:
            f.write("id,product_id,quantity\n")
            for j in range(1000):
                f.write(f"{j},{j % args.rows},1\n")
            f.write(f"1000,{sku},1\n1001,{sku+1},1\n")
        incremental, change = timed("update", package, db)
        fresh = work / "fresh.sqlite"
        rebuild, build = timed("build", package, fresh, "products", "id")
        check, report = timed("validate", package, db, errors=1)
        _, control = timed("validate", package, fresh, errors=1)
        assert report["errors"] == control["errors"] and report["errors"][0]["row"] == 1002
        assert change["stats"]["parsedRows"] == change["stats"]["changedKeys"] == 100
        assert build["stats"]["parsedRows"] == args.rows + 100*(i+1)
        records.append(dict(round=i+1, update_ms=incremental, rebuild_ms=rebuild, validate_ms=check))
        fresh.unlink()
    print(json.dumps(dict(platform=platform.platform(), node=subprocess.check_output(
        ["node", "-v"], text=True).strip(), initial_rows=args.rows, initial_build_ms=initial,
        append_rows_per_round=100, probe_rows_per_round=1002, final_index_bytes=db.stat().st_size,
        median_ms={k: statistics.median(row[k] for row in records)
                   for k in ("update_ms","rebuild_ms","validate_ms")}, rounds=records), indent=2))
