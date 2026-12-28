"""Check typed key and row certification upgrades against a compiled earlier CLI."""
import argparse
import csv
import json
from pathlib import Path
import tempfile

from test_index_rowrule_migration import CURRENT, index


LOCAL = "2024-02-29T03:04:05"
UTC = LOCAL + "Z"
PATTERN = "%Y-%m-%dT%H:%M:%S"


def table(path, fields, rows, encoding="utf-8"):
    with path.open("w", encoding=encoding, newline="") as out:
        if encoding.startswith("utf-16"):
            out.write("\ufeff")
        writer = csv.writer(out)
        writer.writerow([field["name"] for field in fields])
        writer.writerows(rows)


def snapshot(root, old, encoding, fields, row, probes, values):
    root.mkdir()
    keys = [field["name"] for field in probes]
    parent = dict(name="parent", path="parent.csv", encoding=encoding, schema="fields.json")
    child = dict(name="child", path="child.csv", schema=dict(fields=probes, foreignKeys=[
        dict(fields=keys, reference=dict(resource="parent", fields=keys))]))
    package = root / "datapackage.json"
    package.write_text(json.dumps(dict(resources=[parent, child])), encoding="utf-8")
    (root / "fields.json").write_text(json.dumps(dict(fields=fields)), encoding="utf-8")
    table(root / "parent.csv", fields, [row], encoding)
    table(root / "child.csv", probes, [values])
    saved = root / "old.db"
    assert index(old, "build", package, saved, "parent", *keys)["revision"] == 1
    assert index(old, "validate", package, saved)["ok"]
    assert index(CURRENT, "verify", saved)["revision"] == 1
    return package, saved


def stale(cli, package, db):
    original = db.read_bytes()
    for action in ("validate", "update"):
        error = index(cli, action, package, db, code=2)["error"]
        assert "build a new index" in error, error
    assert db.read_bytes() == original


def local_time(root, old, encoding, suffix, literal):
    fields = [dict(name="k", type="datetime", format=PATTERN + suffix)]
    probes = [dict(name="k", type="datetime", format="any")]
    package, saved = snapshot(root, old, encoding, fields, [LOCAL + literal], probes, [UTC])
    stale(CURRENT, package, saved)
    rebuilt = root / "rebuilt.db"
    assert index(CURRENT, "build", package, rebuilt, "parent", "k")["ok"]
    stale(old, package, rebuilt)
    table(root / "child.csv", probes, [[UTC], [LOCAL]])
    report = index(CURRENT, "validate", package, rebuilt, "--verify-keys", code=1)
    assert [(e["code"], e["row"]) for e in report["errors"]] == [("foreign-key", 1)], report


def topology(root, old, encoding):
    # A non-key field can invalidate a target row even if all its keys are unchanged.
    probes = [dict(name="k", type="integer")]
    fields = probes + [dict(name="shape", type="geojson", format="topojson")]
    valid = '{"type":"Topology","objects":{"line":{"type":"LineString","arcs":[-1]}},"arcs":[[[0,0],[1,1]]]}'
    rounded = valid.replace("-1", "-1.0000000000000000000001")
    package, saved = snapshot(root, old, encoding, fields, ["7", rounded], probes, ["7"])
    stale(CURRENT, package, saved)
    rebuilt = root / "rebuilt.db"
    error = index(CURRENT, "build", package, rebuilt, "parent", "k", code=2)["error"]
    assert "TopoJSON" in error and not rebuilt.exists(), error
    table(root / "parent.csv", fields, [["7", valid]], encoding)
    assert index(CURRENT, "build", package, rebuilt, "parent", "k")["ok"]
    assert index(CURRENT, "validate", package, rebuilt, "--verify-keys")["ok"]


def source_only(root, old):
    # A source-side change never invalidates the target. The source is re-read.
    fields = [{"name": "k", "type": "datetime", "x-moonfriction-temporal": "assume-utc"}]
    probes = [dict(name="k", type="datetime", format=PATTERN)]
    package, saved = snapshot(root, old, "utf-8", fields, [UTC], probes, [LOCAL])
    assert index(CURRENT, "update", package, saved)["stats"]["parsedRows"] == 0
    report = index(CURRENT, "validate", package, saved, "--verify-keys", code=1)
    assert [(e["code"], e["row"]) for e in report["errors"]] == [("foreign-key", 1)], report


def compatible(root, old, encoding, predates_byte_order_fix):
    fields = [dict(name="utc", type="datetime"), dict(name="either", type="datetime", format="any"),
              dict(name="offset", type="datetime", format=PATTERN + "%%%z"),
              dict(name="zone", type="datetime", format=PATTERN + " %Z"),
              dict(name="day", type="date", format="%Y-%m-%d"),
              dict(name="whole", type="integer"), dict(name="amount", type="number"),
              dict(name="fraction", type="number", decimalChar=" ")]
    row = [UTC, UTC, LOCAL + "%+0000", LOCAL + " UTC", "2024-02-29", "7", "8.5", " 5"]
    package, saved = snapshot(root, old, encoding, fields, row, fields, row)
    if predates_byte_order_fix and encoding.startswith("utf-16"):
        stale(CURRENT, package, saved)
        return
    assert index(CURRENT, "update", package, saved)["stats"]["parsedRows"] == 0
    padded = row[:5] + [" 7\t", "\t8.5 ", "0 5"]
    wall = padded.copy()
    wall[1] = LOCAL
    table(root / "child.csv", fields, [padded, wall])
    report = index(CURRENT, "validate", package, saved, "--verify-keys", code=1)
    assert [(e["code"], e["row"]) for e in report["errors"]] == [("foreign-key", 2)], report
    table(root / "parent.csv", fields, [row, wall], encoding)
    assert index(CURRENT, "update", package, saved, "--expect-revision", 1)["revision"] == 2
    assert index(CURRENT, "validate", package, saved, "--verify-keys")["ok"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-cli", required=True, type=Path, help="compiled 0.45.1 CLI")
    parser.add_argument("--pre-utf16", action="store_true", help="older baseline predating the UTF-16 fix")
    if not __debug__:
        parser.error("Python assertions must be enabled")
    args = parser.parse_args()
    baseline = args.baseline_cli.resolve()
    with tempfile.TemporaryDirectory(prefix="moonfriction-fields-") as tmp:
        root = Path(tmp)
        local_time(root / "plain", baseline, "utf-8", "", "")
        local_time(root / "escaped", baseline, "utf-16be", "%%z", "%z")
        local_time(root / "literal", baseline, "utf-16le", "Z", "Z")
        for codec in ("utf-8", "utf-16be"):
            topology(root / ("topology-" + codec), baseline, codec)
            compatible(root / ("compatible-" + codec), baseline, codec, args.pre_utf16)
        if not args.pre_utf16:
            source_only(root / "source", baseline)
    print("Rebuilt local datetime keys and TopoJSON rows. Reused and updated compatible typed keys.")
