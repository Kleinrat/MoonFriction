"""Open snapshots created by an older MoonFriction release using the current CLI."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile


CURRENT = Path(__file__).resolve().with_name("cli.mjs")


def index(cli, *arguments, code=0):
    result = subprocess.run(
        ["node", str(cli), "index", *map(str, arguments)],
        text=True, capture_output=True,
    )
    assert result.returncode == code, (cli, arguments, result.stdout, result.stderr)
    output = result.stdout if result.stdout.strip() else result.stderr
    return json.loads(next(line for line in output.splitlines() if line.startswith("{")))


def compare(directory, baseline, scenario):
    directory.mkdir()
    fields = [{"name": "start", "type": "integer"}, {"name": "end", "type": "number"}]
    schema = {"fields": fields}
    if scenario == "row-rule":
        schema["x-moonfriction-rowRules"] = [{"left": "start", "op": "<", "right": "end"}]
    if scenario == "decimal-bound":
        # The old shortlex comparison treated 1.3 as smaller than 1.21.
        fields[1]["constraints"] = {"maximum": 1.21}
    package = directory / "datapackage.json"
    (directory / "target.schema.json").write_text(json.dumps(schema), encoding="utf-8")
    package.write_text(json.dumps({"resources": [
        {"name": "cycles", "path": "cycles.csv", "schema": "target.schema.json"},
        {"name": "uses", "path": "uses.csv", "schema": {
            "fields": [{"name": "ref", "type": "integer"}],
            "foreignKeys": [{"fields": "ref", "reference": {"resource": "cycles", "fields": "start"}}],
        }},
    ]}), encoding="utf-8")
    target = directory / "cycles.csv"
    target.write_text("start,end\n4," + ("1.3\n" if scenario == "decimal-bound" else "4\n"), encoding="utf-8")
    (directory / "uses.csv").write_text("ref\n4\n", encoding="utf-8")
    old = directory / "old.sqlite"
    assert index(baseline, "build", package, old, "cycles", "start")["revision"] == 1
    assert index(baseline, "validate", package, old)["ok"]
    assert index(CURRENT, "verify", old)["revision"] == 1
    if scenario == "unaffected":
        assert index(CURRENT, "update", package, old)["stats"]["parsedRows"] == 0
        assert index(CURRENT, "validate", package, old)["ok"]
        return
    for command in ["validate", "update"]:
        stale = index(CURRENT, command, package, old, code=2)
        assert "build a new index" in stale["error"], stale
    new = directory / "new.sqlite"
    rejected = index(CURRENT, "build", package, new, "cycles", "start", code=2)
    assert ("Expected start < end" if scenario == "row-rule" else "maximum") in rejected["error"], rejected
    assert not new.exists()
    target.write_text("start,end\n4," + ("1.2\n" if scenario == "decimal-bound" else "5\n"), encoding="utf-8")
    assert index(CURRENT, "build", package, new, "cycles", "start")["ok"]
    assert index(CURRENT, "validate", package, new)["ok"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-cli", required=True, type=Path, help="compiled 0.25.0 or 0.26.0 CLI")
    baseline = parser.parse_args().baseline_cli.resolve()
    with tempfile.TemporaryDirectory(prefix="moonfriction-index-migration-") as tmp:
        for scenario in ["row-rule", "decimal-bound", "unaffected"]:
            compare(Path(tmp) / scenario, baseline, scenario)
    print("Legacy snapshots: rebuilt row rules and decimal bounds, reused unchanged numeric schema.")
