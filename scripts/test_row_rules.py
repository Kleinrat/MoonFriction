"""Replay row comparisons against Python Decimal, SQLite and the public CLI."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
import operator
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/row-rules"
CLI = ROOT / "scripts/cli.mjs"
CYCLES_SHA = "d490966de6504ffec912420e8a8c0706775d766afa3ac52c3004494cf0eaac6a"
INPUT_SHA = "f05b75bca25b12d1849152d78e67e0e8f0247faef38bf312320c6231a7ab5072"
UPSTREAM = "8c22bca1c702183dfb978bae267b96ee71f2d4b1"
OPS = {"<": operator.lt, "<=": operator.le, "=": operator.eq}


def cli(*args, executable=CLI):
    process = subprocess.run(["node", executable, *args], capture_output=True, encoding="utf-8")
    if not process.stdout:
        raise AssertionError((args, process.returncode, process.stderr))
    return json.loads(process.stdout), process.returncode


def example(name):
    rules = json.loads((EXAMPLES / (name + ".schema.json")).read_text(encoding="utf-8"))
    return (EXAMPLES / (name + ".csv")).read_bytes(), rules


def reference(data, schema, cents):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8"), newline=""), strict=True)
    assert reader.fieldnames == [f["name"] for f in schema["fields"]]
    start = reader.line_num + 1
    failures = []
    with sqlite3.connect(":memory:") as sql:
        for row_no, row in enumerate(reader, 1):
            for rule in schema["x-moonfriction-rowRules"]:
                left, op, right = rule["left"], rule["op"], rule["right"]
                raw = row[left], row[right]
                try:
                    a, b = map(Decimal, raw)
                except InvalidOperation:
                    continue  # Missing and invalid fields retain their own field diagnostics.
                passed = OPS[op](a, b)
                if cents:
                    # Both source columns have exactly two fractional digits in this case.
                    # Removing the dot in SQL gives integer cents within signed 64-bit range.
                    assert all(re.fullmatch(r"-?\d+\.\d\d", cell) for cell in raw)
                    expression = "CAST(replace(?, '.', '') AS INTEGER)"
                else:
                    expression = "CAST(? AS NUMERIC)"
                sql_passed, = sql.execute(f"SELECT {expression} {op} {expression}", raw).fetchone()
                assert passed == bool(sql_passed), (row_no, rule, raw)
                if not passed:
                    failures.append((row_no, start, reader.line_num, left, op, right, a, b))
            start = reader.line_num + 1
    return failures


def verify(folder, name, data, schema, *, findings=0, field_errors=(), cents=False):
    path = folder / (name + ".csv")
    rules = folder / (name + ".schema.json")
    package = folder / "datapackage.json"
    path.write_bytes(data)
    rules.write_text(json.dumps(schema), encoding="utf-8")
    package.write_text(json.dumps({"resources": [{"name": name, "path": path.name,
                                                "schema": rules.name}]}), encoding="utf-8")
    expected = reference(data, schema, cents)
    assert len(expected) == findings, (name, expected)
    for command in (["validate", package], ["validate-stream", rules, path, "--max-errors", "20"]):
        report, status = cli(*command)
        assert status == int(bool(findings or field_errors)), (command, report)
        actual = []
        other = []
        for e in report["errors"]:
            if e["code"] != "row-rule":
                other.append((e["code"], e["row"], e["field"]))
                continue
            match = re.fullmatch(r"Expected (\w+) (<=|<|=) (\w+) \(\1=([^,]+), \3=([^)]+)\)", e["message"])
            assert match and match[1] == e["field"], e
            where = e["source"]
            assert Path(where["path"]).name == path.name, e
            actual.append((e["row"], where["startLine"], where["endLine"], match[1],
                           match[2], match[3], Decimal(match[4]), Decimal(match[5])))
        assert sorted(actual) == sorted(expected), (name, command[0], actual, expected)
        assert sorted(other) == sorted(field_errors), (name, command[0], other, field_errors)
    return expected


def baseline_checks(folder, old_cli, changed, cycles):
    manifest = folder / "datapackage.json"
    (folder / "cycles.csv").write_bytes(changed)
    (folder / "cycles.schema.json").write_text(json.dumps(cycles), encoding="utf-8")
    manifest.write_text(json.dumps({"resources": [{"name": "cycles", "path": "cycles.csv",
                                                   "schema": "cycles.schema.json"}]}), encoding="utf-8")
    before, code = cli("validate", manifest, executable=old_cli)
    assert (code, before["ok"], before["errors"], before["resources"]) == (
        0, True, [], [{"name": "cycles", "rows": 7}]), before
    now, code = cli("validate", manifest)
    assert code == 1 and len(now["errors"]) == 1, now
    defect, = now["errors"]
    assert (defect["code"], defect["row"], defect["source"]["startLine"],
            defect["source"]["endLine"]) == ("row-rule", 3, 4, 4), defect

    maximum = {"fields": [{"name": "temperature", "type": "number", "constraints": {"maximum": 1.3}}]}
    (folder / "cycles.schema.json").write_text(json.dumps(maximum), encoding="utf-8")
    (folder / "cycles.csv").write_bytes(b"temperature\n1.21\n")
    wrong, code = cli("validate", manifest, executable=old_cli)
    assert code == 1 and [(e["code"], e["field"], e["row"]) for e in wrong["errors"]] == [
        ("maximum", "temperature", 1)], wrong
    fixed, code = cli("validate", manifest)
    assert code == 0 and fixed["ok"] and fixed["errors"] == [] and fixed["resources"][0]["rows"] == 1
    return {
        "version": "0.26.0", "commit": "778e708f8af75e9d6b2e8e2488be0927dc9f0eff",
        "changed_cycle": {"before_rows": 7, "before_errors": 0, "after_errors": 1,
                          "after_code": defect["code"], "physical_line": defect["source"]["startLine"]},
        "maximum": {"value": "1.21", "maximum": "1.3", "before_code": "maximum", "after_errors": 0},
    }


def run(producer, baseline_cli):
    data, cycles = example("cycles")
    assert hashlib.sha256(data).hexdigest() == CYCLES_SHA
    if producer:
        samples = producer / "examples/mathworks-nine.txt"
        assert hashlib.sha256(samples.read_bytes()).hexdigest() == INPUT_SHA
        result = subprocess.run(["node", "cmd/rainflow.mjs", samples.resolve()],
                                cwd=producer, check=True, stdout=subprocess.PIPE)
        assert result.stdout == data, "Producer output differs from the pinned seven-cycle CSV"
    complete, status = cli("validate", EXAMPLES / "datapackage.json")
    assert status == 0 and {r["name"]: r["rows"] for r in complete["resources"]} == {
        "cycles": 7, "inventory": 3, "temperatures": 3,
    }, complete
    with tempfile.TemporaryDirectory(prefix="moonfriction-row-rules-") as tmp:
        work = Path(tmp)
        verify(work, "cycles", data, cycles)
        assert data.splitlines()[3] == b"4,5,4,1,2"
        changed = data.replace(b"\n4,5,4,1,2\n", b"\n4,4,4,1,2\n", 1)
        rows = verify(work, "cycles", changed, cycles, findings=1)
        assert rows == [(3, 4, 4, "start_index", "<", "end_index", 4, 4)]
        verify(work, "cycles", data, cycles)
        assert (work / "cycles.csv").read_bytes() == data

        inventory, stock = example("inventory")
        verify(work, "inventory", inventory, stock)
        verify(work, "inventory", inventory.replace(b"steel,3,8,8", b"steel,9,8,7"),
               stock, findings=2)
        verify(work, "inventory", inventory.replace(b"wood,12,12,12.00", b"wood,,12,invalid"),
               stock, field_errors=[("type", 1, "counted")])
        big = inventory.replace(b"steel,3,8,8", b"steel,9007199254740993,9007199254740992,9007199254740992")
        verify(work, "inventory", big, stock, findings=1)

        temperatures, temp = example("temperatures")
        verify(work, "temperatures", temperatures, temp)
        failing = temperatures.replace(b"1.21,1.3", b"1.9,1.11")
        result = verify(work, "temperatures", failing, temp, findings=1)
        assert result[0][0:3] == (2, 3, 4)
        precise = b"place,low_c,high_c\nprecision,9007199254740993.02,9007199254740993.01\n"
        verify(work, "temperatures", precise, temp, findings=1, cents=True)
        missing = temperatures.replace(b"19.5,23.25", b",23.25")
        verify(work, "temperatures", missing, temp, field_errors=[("required", 3, "low_c")])

        invalid = json.loads(json.dumps(cycles))
        invalid["x-moonfriction-rowRules"][0]["right"] = "absent_index"
        (work / "cycles.schema.json").write_text(json.dumps(invalid), encoding="utf-8")
        (work / "datapackage.json").write_text(json.dumps({"resources": [{
            "name": "cycles", "path": "cycles.csv", "schema": "cycles.schema.json"
        }]}), encoding="utf-8")
        for command in (["validate", work / "datapackage.json"],
                        ["validate-stream", work / "cycles.schema.json", work / "cycles.csv"]):
            report, code = cli(*command)
            assert code != 0 and any(e["code"] == "row-rule-schema" and e["row"] == 0
                                     for e in report["errors"]), report
        summary = {"basic": {
            "producer_commit": UPSTREAM, "upstream_csv_sha256": CYCLES_SHA,
            "regenerated_with_producer": bool(producer), "clean_resource_rows": {
                "cycles": 7, "inventory": 3, "temperatures": 3},
            "cycle_replay": {"original_errors": 0, "changed_errors": 1,
                             "changed_source_line": 4, "start_index": 4, "end_index": 4,
                             "restored_errors": 0},
            "inventory_changed_rules": 2, "temperature_source_lines": [3, 4],
            "numeric_cases": ["integer beyond 2^53", "fractional digit ordering", "exact hundredths"],
            "oracles": ["Python Decimal", "SQLite"], "paths": ["validate", "validate-stream"]}}
        if baseline_cli:
            summary["baseline"] = baseline_checks(work, baseline_cli, changed, cycles)
    return summary


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--producer", type=Path, help="Built MoonRainflow checkout; compare its actual CLI output")
    args.add_argument("--baseline-cli", type=Path, help="Built scripts/cli.mjs from MoonFriction v0.26.0")
    args.add_argument("--json", action="store_true", help="Emit the verified results as JSON")
    options = args.parse_args()
    report = run(options.producer, options.baseline_cli)
    if options.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("MoonRainflow: 7 original records passed; edited CSV line 4 failed with "
              "start_index=4 and end_index=4; restored original: 7 passed.")
        print("Inventory and temperatures: all checks passed; batch and streaming results agree "
              "with Python Decimal and SQLite, including temperature CSV lines 3-4.")
        print("Original SHA-256:", CYCLES_SHA)
        if options.baseline_cli:
            print("v0.26.0 accepted the edited cycle; it also rejected 1.21 with maximum 1.3. "
                  "The current CLI rejects the cycle and accepts 1.21.")
