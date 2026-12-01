"""Replay a ten-byte CSV against a Python reader, MoonFriction, and optionally v0.25.0."""
import argparse
import codecs
import csv
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(cli, args, status=0):
    proc = subprocess.run(["node", str(cli), *map(str, args)], capture_output=True, encoding="utf-8")
    assert proc.returncode == status, (args, proc.returncode, proc.stdout, proc.stderr)
    return json.loads(proc.stdout)


def check(cli, baseline=None):
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        source = directory / "input.csv"
        key = "\ufeff001"
        source.write_bytes(codecs.BOM_UTF8 + (key + "\n").encode())
        with source.open(encoding="utf-8-sig", newline="") as f:
            assert list(csv.reader(f, strict=True)) == [[key]]
        schema = directory / "schema.json"
        dialect = directory / "dialect.json"
        descriptor = directory / "datapackage.json"
        schema.write_text(json.dumps({"fields": [{"name": "id", "type": "string", "constraints": {"enum": [key]}}]}))
        dialect.write_text('{"header":false}')
        descriptor.write_text(json.dumps({"resources": [{"name": "records", "path": source.name,
                                                         "schema": schema.name, "dialect": dialect.name}]}))
        batch = ["validate", descriptor]
        stream = ["validate-stream", schema, source, "--dialect", dialect]
        report = {"bytes_hex": source.read_bytes().hex(), "python_first_field": ascii(key),
                  "current_batch": run(cli, batch)["ok"], "current_stream": run(cli, stream)["ok"]}
        assert report["current_batch"] and report["current_stream"]
        if baseline:
            old = run(baseline, batch, status=1)
            error, = old["errors"]
            assert (old["ok"], error["code"], error["row"], error["field"]) == (False, "enum", 1, "id")
            assert run(baseline, stream)["ok"]
            report.update(baseline="0.25.0", baseline_batch="enum at row 1", baseline_stream="passed")
        out = directory / "out.csv"
        normalized = run(cli, ["csv", "normalize", source, out, "--dialect", dialect])
        assert (normalized["records"], normalized["columns"]) == (1, 1)
        with out.open(encoding="utf-8-sig", newline="") as f:
            assert list(csv.reader(f, strict=True)) == [[key]]
        report["normalized_hex"] = out.read_bytes().hex()

        # Each resource part has its own signature, for CSV as well as JSON.
        second = directory / "second.csv"
        second.write_bytes(source.read_bytes())
        data = json.loads(descriptor.read_text())
        data["resources"][0]["path"] = [source.name, second.name]
        descriptor.write_text(json.dumps(data))
        assert run(cli, batch)["resources"][0]["rows"] == 2
        for part in ("one.json", "two.json"):
            (directory / part).write_bytes(codecs.BOM_UTF8 + json.dumps([{"id": key}]).encode())
        data["resources"][0].update(path=["one.json", "two.json"], format="json")
        del data["resources"][0]["dialect"]
        descriptor.write_text(json.dumps(data))
        assert run(cli, batch)["resources"][0]["rows"] == 2
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    parser.add_argument("--baseline-cli", type=Path, help="Optional built CLI at tag v0.25.0")
    opts = parser.parse_args()
    print(json.dumps(check(opts.cli.resolve(), opts.baseline_cli and opts.baseline_cli.resolve()), indent=2))
