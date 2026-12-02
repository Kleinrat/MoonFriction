"""Upgrade a populated 0.28 snapshot and compare it with a fresh stable index."""
import argparse
from pathlib import Path
import shutil
import tempfile

from test_index_rowrule_migration import CURRENT, index

SHOP = Path(__file__).resolve().parents[1] / "examples/shop"


def check(baseline, work):
    shutil.copytree(SHOP, work / "shop")
    descriptor = work / "shop/datapackage.json"
    saved = work / "saved.sqlite"
    fresh = work / "fresh.sqlite"
    assert index(baseline, "build", descriptor, saved, "products", "id")["revision"] == 1
    assert index(CURRENT, "verify", saved)["revision"] == 1
    assert index(CURRENT, "validate", descriptor, saved, "--verify-keys")["ok"]
    with (descriptor.parent / "orders.csv").open("a", encoding="utf-8") as out:
        out.write("103,3,1\n")
    before = index(CURRENT, "validate", descriptor, saved, code=1)
    assert [(e["code"], e["field"], e["source"]["startLine"]) for e in before["errors"]] == [
        ("foreign-key", "product_id", 4)
    ]
    with (descriptor.parent / "products.csv").open("a", encoding="utf-8") as out:
        out.write("3,new-product\n")
    assert index(CURRENT, "update", descriptor, saved, "--expect-revision", 1)["revision"] == 2
    assert index(CURRENT, "build", descriptor, fresh, "products", "id")["revision"] == 1
    for db in (saved, fresh):
        result = index(CURRENT, "validate", descriptor, db, "--verify-keys")
        assert result["ok"] and result["resources"] == [{"name": "orders", "rows": 3}], result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-cli", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="moonfriction-stable-index-") as tmp:
        check(args.baseline_cli.resolve(), Path(tmp))
    print("0.28.0 snapshot opened at revision 1, detected a missing reference on line 4, "
          "and matched a fresh build after updating to revision 2.")
