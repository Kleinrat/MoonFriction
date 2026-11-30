"""SQLite-backed acceptance test for the persistent/incremental foreign-key index.

Contract exercised (each invocation is a separate process):

    node scripts/cli.mjs index build PACKAGE.json INDEX.sqlite products region sku
    node scripts/cli.mjs index update PACKAGE.json INDEX.sqlite
    node scripts/cli.mjs index validate PACKAGE.json INDEX.sqlite
    node scripts/cli.mjs index verify INDEX.sqlite

Exit codes: 0 success, 1 FK/data errors, 2 infrastructure/stale-snapshot refusal.
The package uses target shards and one source CSV. Target duplicates are allowed
(no primaryKey); missing components are skipped by the index policy. Leading-zero
SKUs and SKUs above 2^53 are kept as logical integers in both CSV and SQLite.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "cli.mjs"
BASE = 2 ** 53
MAX_SAMPLES = 100


@dataclass
class Product:
    shard: str
    region: Optional[str]
    sku: Optional[int]
    sku_text: Optional[str] = None


@dataclass
class Order:
    region: Optional[str]
    sku: Optional[int]
    sku_text: Optional[str] = None


@dataclass
class State:
    shards: List[str]
    products: List[Product]
    orders: List[Order]
    next_sku: int = field(default=BASE + 1000)


def sku_csv(value: Order | Product) -> str:
    if value.sku is None:
        return ""
    if value.sku_text is not None:
        return value.sku_text
    return str(value.sku)


def region_csv(value: Optional[str]) -> str:
    return "" if value is None else value


def write_package(package: Path, state: State) -> None:
    package.mkdir(parents=True, exist_ok=True)
    for shard in state.shards:
        with (package / shard).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(["region", "sku"])
            for product in state.products:
                if product.shard == shard:
                    writer.writerow([region_csv(product.region), sku_csv(product)])
    with (package / "orders.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["region", "sku"])
        for order in state.orders:
            writer.writerow([region_csv(order.region), sku_csv(order)])
    descriptor = {
        "name": "index-rounds",
        "resources": [
            {
                "name": "products",
                "path": list(state.shards),
                "format": "csv",
                "schema": {
                    "fields": [
                        {"name": "region", "type": "string"},
                        {"name": "sku", "type": "integer"},
                    ],
                },
            },
            {
                "name": "orders",
                "path": "orders.csv",
                "format": "csv",
                "schema": {
                    "fields": [
                        {"name": "region", "type": "string"},
                        {"name": "sku", "type": "integer"},
                    ],
                    "foreignKeys": [
                        {
                            "fields": ["region", "sku"],
                            "reference": {
                                "resource": "products",
                                "fields": ["region", "sku"],
                            },
                        }
                    ],
                },
            },
        ],
    }
    (package / "datapackage.json").write_text(
        json.dumps(descriptor, indent=2) + "\n", encoding="utf-8"
    )


def valid_keys(state: State) -> List[Tuple[str, int]]:
    keys: List[Tuple[str, int]] = []
    seen = set()
    for product in state.products:
        if product.region is not None and product.sku is not None:
            key = (product.region, product.sku)
            if key not in seen:
                seen.add(key)
                keys.append(key)
    return keys


def expected_from_sqlite(state: State) -> Set[Tuple]:
    """Independent SQL anti-join; returns all diagnostics, not just 100 samples."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE TABLE catalog(region TEXT, sku INTEGER)")
        db.execute("CREATE TABLE orders(row INTEGER PRIMARY KEY, region TEXT, sku INTEGER)")
        for product in state.products:
            if product.region is not None and product.sku is not None:
                db.execute(
                    "INSERT INTO catalog VALUES (?, ?)", (product.region, product.sku)
                )
        for index, order in enumerate(state.orders, 1):
            db.execute(
                "INSERT INTO orders VALUES (?, ?, ?)",
                (index, order.region, order.sku),
            )
        cursor = db.execute(
            """
            SELECT o.row
            FROM orders o
            WHERE o.region IS NOT NULL
              AND o.sku IS NOT NULL
              AND NOT EXISTS (
                SELECT 1 FROM catalog c
                WHERE c.region = o.region AND c.sku = o.sku
              )
            ORDER BY o.row
            """
        )
        return {
            ("foreign-key", "orders", "region, sku", row, "orders.csv", row + 1, row + 1)
            for (row,) in cursor
        }
    finally:
        db.close()


def initial_state() -> State:
    shards = ["products-a.csv", "products-b.csv"]
    products: List[Product] = []
    for i in range(40):
        shard = shards[0] if i < 20 else shards[1]
        sku = BASE + i
        text = ("0" + str(sku)) if i in (3, 13) else str(sku)
        products.append(Product(shard, f"r{i % 5:02d}", sku, text))
    # Deliberately duplicate target keys: the index must behave as a set.
    for i in (0, 1):
        products.append(Product(shards[1], f"r{i % 5:02d}", BASE + i, str(BASE + i)))
    # Deliberately incomplete targets: they must not become reference keys.
    products.append(Product(shards[1], None, BASE + 500, None))
    products.append(Product(shards[1], "r00", None, None))
    state = State(shards=shards, products=products, orders=[], next_sku=BASE + 1000)
    keys = valid_keys(state)
    for i in range(45):
        region, sku = keys[i % len(keys)]
        text = ("00" + str(sku)) if i % 13 == 0 else str(sku)
        state.orders.append(Order(region, sku, text))
    # Sparse deterministic source-side corner cases.
    state.orders.append(Order("unknown", BASE, None))
    state.orders.append(Order("r00", BASE + 999_999, None))
    state.orders.append(Order(None, BASE + 1, None))
    state.orders.append(Order("r01", None, None))
    state.orders.append(Order("r02", BASE + 2, "00" + str(BASE + 2)))
    return state


def add_products(state: State, shard: str, count: int) -> None:
    for _ in range(count):
        sku = state.next_sku
        state.next_sku += 1
        state.products.append(Product(shard, f"r{sku % 5:02d}", sku, str(sku)))


def add_valid_orders(state: State, count: int) -> None:
    keys = valid_keys(state)
    for i in range(count):
        region, sku = keys[i % len(keys)]
        text = ("0" + str(sku)) if i % 7 == 0 else str(sku)
        state.orders.append(Order(region, sku, text))


def apply_round(state: State, round_number: int) -> bool:
    """Apply one real mutation. Returns whether target shards/content changed."""
    if round_number == 1:
        add_products(state, "products-b.csv", 5)
        add_valid_orders(state, 5)
        return True
    if round_number == 2:
        # Change a target key value; no primary key forces a set-based update.
        state.products[0].sku = state.next_sku
        state.products[0].sku_text = str(state.next_sku)
        state.next_sku += 1
        add_valid_orders(state, 2)
        return True
    if round_number == 3:
        # Truncate one target shard, leaving references dangling.
        a_rows = [p for p in state.products if p.shard == "products-a.csv"]
        others = [p for p in state.products if p.shard != "products-a.csv"]
        state.products = a_rows[:5] + others
        return True
    if round_number == 4:
        if "products-c.csv" not in state.shards:
            state.shards.append("products-c.csv")
        add_products(state, "products-c.csv", 5)
        add_valid_orders(state, 3)
        return True
    if round_number == 5:
        state.products = [
            p for p in state.products if p.shard != "products-c.csv"
        ]
        state.shards = [s for s in state.shards if s != "products-c.csv"]
        return True
    if round_number == 6:
        for product in list(state.products[:2]):
            state.products.append(
                Product("products-b.csv", product.region, product.sku, product.sku_text)
            )
        return True
    if round_number == 7:
        # Leading-zero SKU and another >2^53 key, plus valid references.
        add_products(state, "products-b.csv", 2)
        state.products[-2].sku_text = "00" + str(state.products[-2].sku)
        add_valid_orders(state, 3)
        return True
    if round_number == 8:
        # Incomplete target rows must be ignored by the index.
        state.products.append(Product("products-b.csv", None, state.next_sku, None))
        state.next_sku += 1
        state.products.append(Product("products-b.csv", "r00", None, None))
        return True
    if round_number == 9:
        # Truncate the target heavily, then append references to removed rows.
        state.products = state.products[:10]
        for i in range(10):
            if i % 3 == 0:
                state.orders.append(Order("r00", BASE + 10_000 + i, None))
            else:
                state.orders.append(Order("r00", BASE + i, None))
        return True
    if round_number == 10:
        # Explicit zero-change round.
        return False
    raise ValueError("unknown round %d" % round_number)


def normalize_error(error: dict) -> Tuple:
    source = error.get("source")
    if not isinstance(source, dict):
        raise AssertionError("diagnostic has no source object: %r" % (error,))
    path = source.get("path")
    return (
        error.get("code"),
        error.get("resource"),
        error.get("field"),
        error.get("row"),
        path,
        source.get("startLine"),
        source.get("endLine"),
    )


def run_cli(args: List[str], expected_code: int) -> subprocess.CompletedProcess:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("node executable not found on PATH")
    command = [node, str(CLI), "index"] + args
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if completed.returncode != expected_code:
        raise AssertionError(
            "command %r returned %d, expected %d\nstdout=%s\nstderr=%s"
            % (
                command,
                completed.returncode,
                expected_code,
                completed.stdout[:2000],
                completed.stderr[:2000],
            )
        )
    return completed


def check_validate(
    package: Path,
    index: Path,
    expected: Set[Tuple],
) -> Set[Tuple]:
    expected_code = 0 if not expected else 1
    completed = run_cli(
        ["validate", str(package / "datapackage.json"), str(index)],
        expected_code,
    )
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            "validate stdout is not JSON: %s\n%s"
            % (exc, completed.stdout[:2000])
        ) from exc
    if not isinstance(report, dict):
        raise AssertionError("validate JSON is not an object")
    if report.get("complete") is not True:
        raise AssertionError("validate did not complete: %r" % (report.get("complete"),))
    errors = report.get("errors")
    if not isinstance(errors, list):
        raise AssertionError("validate errors is not an array")
    if len(errors) > MAX_SAMPLES:
        raise AssertionError("validate returned more than %d samples" % MAX_SAMPLES)
    if len(expected) > MAX_SAMPLES:
        raise AssertionError("fixture has %d expected errors; contract samples at most %d"
                             % (len(expected), MAX_SAMPLES))
    if report.get("error_count") != len(expected):
        raise AssertionError(
            "error_count=%r, SQLite expected %d"
            % (report.get("error_count"), len(expected))
        )
    if bool(report.get("ok")) != (len(expected) == 0):
        raise AssertionError(
            "ok=%r incompatible with %d expected errors"
            % (report.get("ok"), len(expected))
        )
    actual = {normalize_error(error) for error in errors}
    if len(actual) != len(errors):
        raise AssertionError("validate returned duplicate diagnostics")
    if actual != expected:
        missing = sorted(expected - actual)[:5]
        extra = sorted(actual - expected)[:5]
        raise AssertionError(
            "diagnostics differ: missing=%r extra=%r expected=%d actual=%d"
            % (missing, extra, len(expected), len(actual))
        )
    return actual


def run_rounds(work: Path) -> None:
    package = work / "package"
    state = initial_state()
    write_package(package, state)
    current_index = work / "index.sqlite"
    run_cli(["build", str(package / "datapackage.json"), str(current_index), "products", "region", "sku"], 0)
    expected = expected_from_sqlite(state)
    check_validate(package, current_index, expected)
    run_cli(["verify", str(current_index)], 0)

    for round_number in range(1, 11):
        target_changed = apply_round(state, round_number)
        if round_number != 10:
            write_package(package, state)
        expected = expected_from_sqlite(state)
        if len(expected) > MAX_SAMPLES:
            raise AssertionError("round %d has too many errors: %d" % (round_number, len(expected)))
        if target_changed:
            # Old snapshot must be refused as stale, not treated as data errors.
            run_cli(
                ["validate", str(package / "datapackage.json"), str(current_index)], 2
            )
        else:
            check_validate(package, current_index, expected)
        run_cli(["update", str(package / "datapackage.json"), str(current_index)], 0)
        incremental = check_validate(package, current_index, expected)
        run_cli(["verify", str(current_index)], 0)

        fresh = work / ("fresh-%02d.sqlite" % round_number)
        run_cli(
            ["build", str(package / "datapackage.json"), str(fresh), "products", "region", "sku"],
            0,
        )
        from_zero = check_validate(package, fresh, expected)
        run_cli(["verify", str(fresh)], 0)
        if incremental != from_zero:
            raise AssertionError("round %d incremental and fresh results differ" % round_number)
        print(
            "round %02d: changed=%s expected_errors=%d incremental_ok=fresh_ok=true"
            % (round_number, target_changed, len(expected)),
            file=sys.stderr,
            flush=True,
        )
    print(json.dumps({"ok": True, "rounds": 10, "final_errors": len(expected)}, indent=2))


def self_test() -> None:
    with tempfile.TemporaryDirectory(prefix="mf-index-selftest-") as temporary:
        package = Path(temporary) / "package"
        state = initial_state()
        write_package(package, state)
        descriptor = json.loads((package / "datapackage.json").read_text(encoding="utf-8"))
        if descriptor["resources"][0]["path"] != state.shards:
            raise AssertionError("target shard names were not preserved")
        counts = []
        expected = expected_from_sqlite(state)
        for error in expected:
            if error[5] != error[3] + 1 or error[6] != error[3] + 1:
                raise AssertionError("unexpected source lines: %r" % (error,))
        counts.append({"round": 0, "target_changed": False, "expected_errors": len(expected)})
        for round_number in range(1, 11):
            changed = apply_round(state, round_number)
            if round_number != 10:
                write_package(package, state)
            descriptor = json.loads((package / "datapackage.json").read_text(encoding="utf-8"))
            if descriptor["resources"][0]["path"] != state.shards:
                raise AssertionError("round %d lost target shard names" % round_number)
            expected = expected_from_sqlite(state)
            if len(expected) > MAX_SAMPLES:
                raise AssertionError("self-test round %d has %d errors" % (round_number, len(expected)))
            for error in expected:
                if error[5] != error[3] + 1 or error[6] != error[3] + 1:
                    raise AssertionError("unexpected source lines: %r" % (error,))
            counts.append({"round": round_number, "target_changed": changed, "expected_errors": len(expected)})
        print(json.dumps({"self_test": "ok", "rounds": counts}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="run fixture/SQLite checks without the CLI")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if not CLI.is_file():
        raise SystemExit("CLI not found: %s (use --self-test before it is implemented)" % CLI)
    with tempfile.TemporaryDirectory(prefix="mf-index-rounds-") as temporary:
        run_rounds(Path(temporary))


if __name__ == "__main__":
    main()
