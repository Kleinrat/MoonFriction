"""Offline acceptance: compare snapshots, verify a producer's batch, trace and repair."""
import json
from pathlib import Path
from shutil import copytree, copyfile
from subprocess import run
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def cli(status, *parts):
    proc = run(["node", str(ROOT / "scripts/cli.mjs"), "csv", *map(str, parts)],
               capture_output=True, encoding="utf-8", timeout=60)
    if proc.returncode != status:
        raise RuntimeError(f"{parts[0]}: {proc.returncode}, {proc.stderr[:500]} {proc.stdout[:500]}")
    if "--external" in parts:
        return [json.loads(line) for line in proc.stdout.splitlines()]
    return json.loads(proc.stdout)


def check(work):
    base = work / "tables"
    copytree(ROOT / "examples/csv-trace", base)
    before = base / "before/products.csv"
    received = base / "after/products.csv"
    # In this controlled exercise the producer independently expects both
    # products for today's shipment. An old file alone cannot establish that.
    source = work / "expected.csv"
    source.write_text('region,sku,name\nnorth,001,"Notebook\n(current)"\nsouth,001,Notebook\n', encoding="utf-8")
    manifest = work / "delivery.json"
    fields = ["--key", "region", "--key", "sku", "--group", "region"]
    created = cli(0, "manifest", "create", source, manifest, "--batch-id", "demo-01", *fields)
    verify = ["manifest", "verify", manifest, received, "--manifest-sha256", created["manifest_sha256"]]
    compare = ["diagnose", before, received, *fields, "--external", "--cache-dir", work / "cache"]
    trace = ["trace", base / "plan.json"]
    events = cli(1, *compare)
    assert events[-1]["complete"] and events[-1]["missing"] == 1
    missing, = [event for event in events if event["type"] == "missing"]
    assert missing["old_lines"] == [2, 3] and missing["reason"] == "group_disappeared"
    receipt = cli(1, *verify)
    assert receipt["integrity_pin_checked"] and not receipt["file_match"]
    absent, = receipt["report"]["missing"]
    root, = cli(1, *trace)["report"]["roots"]
    assert root["root"]["key"] == missing["key"] == absent["key"] == ["north", "001"]
    paths = {tuple(a["target"]["key"]): a for a in root["affected"]}
    assert len(paths) == len(root["affected"]) == 5
    assert paths[("A",)]["kind"] == "direct_broken"
    assert all(a["kind"] == "potential_downstream" for k, a in paths.items() if k != ("A",))
    assert [s["record"]["table"] for s in paths[("T1",)]["path"]] == ["products", "orders", "events", "audits"]
    print("1. Old CSV lines 2-3: north/001 disappeared. The trusted batch also requires this key.")
    print("2. Order A lost its target. Review S1, E1, E3 and T1 as potential downstream effects.")
    copyfile(source, received)
    assert cli(0, *compare)[-1]["cache_hits"] == 1
    assert cli(0, *verify)["file_match"]
    assert not cli(0, *trace)["report"]["roots"]
    print("3. Re-delivery verified. All three checks passed. Original fixtures are unchanged.")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(Path(directory))
