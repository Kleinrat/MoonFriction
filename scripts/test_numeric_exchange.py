"""Reproduce numeric exchanges with the independent Python Frictionless 5.21.0.

Run after moon build --target js --release, using a Python environment with
frictionless==5.21.0. Pass --cli to replay against another built checkout.
"""
import argparse
import csv
from decimal import Decimal
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import tempfile

from frictionless import Package

ROOT = Path(__file__).resolve().parents[1]


def field(kind="number", **options):
    return {"name": "值", "type": kind, **options}


def cli_report(cli, command, descriptor, *args):
    proc = subprocess.run(["node", str(cli), command, str(descriptor), *map(str, args)],
                          capture_output=True, encoding="utf-8")
    report = json.loads(proc.stdout)
    assert proc.returncode == int(not report["ok"]), (proc.returncode, proc.stderr, report)
    return report


def reference(manifest):
    package = Package(str(manifest))
    report = package.validate().to_descriptor()
    assert not report["errors"], report
    task, = report["tasks"]
    errors = []
    for error in task["errors"]:
        code = {"type-error": "type", "unique-error": "unique"}.get(error["type"])
        if error["type"] == "constraint-error":
            code = error["note"].split('"')[1]
        assert code, error
        assert error["fieldName"] == "值", error
        errors.append((code, error["rowNumber"] - 1, error["rowNumber"]))
    assert report["valid"] == (not errors), report
    values = [Decimal(str(row["值"])) for row in package.get_resource("a").read_rows()] if not errors else []
    return sorted(errors), values


def moon_errors(report):
    errors = []
    for error in report["errors"]:
        assert error["resource"] == "a" and error["field"] == "值", error
        source = error.get("source", {})
        assert source.get("path") == "a.csv" and source.get("startLine") == source.get("endLine"), error
        errors.append((error["code"], error["row"], source["startLine"]))
    assert report["ok"] == (not errors), report
    return sorted(errors)


def exercise(cli, directory, case):
    name, numeric_field, physical, values, expected_errors = case
    directory.mkdir()
    data = directory / "a.csv"
    with data.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["值", "行号"])
        writer.writerows((cell, i) for i, cell in enumerate(physical, 1))
    descriptor = {"resources": [{"name": "a", "path": data.name, "encoding": "utf-8",
                                  "schema": {"fields": [numeric_field, {"name": "行号", "type": "integer"}]}}]}
    manifest = directory / "datapackage.json"
    # Python Frictionless serializes the descriptor: independent producer -> MoonFriction.
    Package.from_descriptor(descriptor, basepath=str(directory)).to_json(str(manifest))
    expected = sorted((code, row, row + 1) for code, row in expected_errors)
    ref_errors, ref_values = reference(manifest)
    assert ref_errors == expected, (name, "reference diagnostic", ref_errors, expected)
    assert ref_values == list(map(Decimal, values)), (name, "reference logical value", ref_values, values)
    for command, args in (("validate", []), ("validate-external", ["--memory-mib", "1"])):
        result = cli_report(cli, command, manifest, *args)
        assert moon_errors(result) == expected, (name, command, result, expected)
        if command == "validate-external":
            assert result["complete"] and result["error_count"] == len(expected), result
        if not expected:
            assert result["resources"] == [{"name": "a", "rows": len(physical)}], result
    target = directory / "moon-export"
    export = cli_report(cli, "export", manifest, target)
    if expected:
        assert not target.exists() and not export["ok"], export
    else:
        # MoonFriction exporter -> independent reader, including exact physical CSV bytes.
        assert export["ok"] and data.read_bytes() == (target / "a.csv").read_bytes(), export
        exported_manifest = target / "datapackage.json"
        assert reference(exported_manifest) == ([], ref_values), name
        assert cli_report(cli, "validate", exported_manifest)["ok"], name
    return not expected


CASES = [
    ("bare_integer_nd", field("integer"), ["９５", "-٩٥", "1２", "𝟡5", "९२२३३७२०३६८५४७७५८०९"],
     ["95", "-95", "12", "95", "9223372036854775809"], []),
    ("bare_decimal_nd", field(), ["９５.００", "1.23e３", "-١.٢٥", ".५"], ["95", "1230", "-1.25", "0.5"], []),
    ("grouped_nd", field(groupChar=",", decimalChar="."),
     ["１,２３４.５０", "١,٢٣٤.٥٠", "१,२३४.५०", "1,２３4.50"], ["1234.5"] * 4, []),
    ("bare_duplicate_nd", field("integer", constraints={"unique": True}),
     ["９５", "95", "١٢", "12"], [], [("unique", 2), ("unique", 4)]),
    ("decimal_shorthand", field(), [".5", "5.", "+.5", "-.5", ".5E1", "5.E-1", "-.0",
                                     ".123456789012345678901", ".1E100000"],
     ["0.5", "5", "0.5", "-0.5", "5", "0.5", "0", "0.123456789012345678901", "1E99999"], []),
    ("decimal_bad_syntax", field(), ["0.5", ".", "+.", "-.", ".E2", ".5E", "5.E+", "-.5e-", "5..", ".5."],
     [], [("type", i) for i in range(2, 11)]),
    ("comma_decimal", field(decimalChar=","), [",5", "5,", "+,5", "-,5", ",5E1"],
     ["0.5", "5", "0.5", "-0.5", "5"], []),
    ("comma_bad_syntax", field(decimalChar=","), [",5", ",", ",5E"], [], [("type", 2), ("type", 3)]),
    ("localized_suffix", field(decimalChar=",", bareNumber=False),
     ["1234.", "€-12,5.", "１２,２５．", "1,25E+2."], ["1234", "-12.5", "12.25", "125"], []),
    ("localized_interior", field(decimalChar=",", bareNumber=False),
     ["1234.", "1.234.", "1.234", "1,2,3."], [], [("type", 2), ("type", 3), ("type", 4)]),
    ("localized_strict", field(decimalChar=",", bareNumber=True),
     ["1234", "1234.", "1.234"], [], [("type", 2), ("type", 3)]),
    ("decimal_bounds", field(constraints={"minimum": ".5", "maximum": "5."}), [".5", "5.", "0.50"],
     ["0.5", "5", "0.5"], []),
    ("decimal_bounds_invalid", field(constraints={"minimum": ".5", "maximum": "5."}),
     [".5", "0.49999999999999999999", "5.00000000000000000001"], [], [("minimum", 2), ("maximum", 3)]),
    ("decimal_enum", field(constraints={"enum": ["+.5", "5."]}), ["0.50", ".5E1"], ["0.5", "5"], []),
    ("decimal_enum_invalid", field(constraints={"enum": ["+.5", "5."]}), ["0.50", ".6"], [], [("enum", 2)]),
    ("decimal_unique", field(constraints={"unique": True}), [".5", "0.50"], [], [("unique", 2)]),
    ("decimal_unique_right", field(constraints={"unique": True}), ["5.", "5"], [], [("unique", 2)]),
    ("unit_integer", field("integer", bareNumber=False, constraints={"minimum": "95元", "maximum": "100元"}),
     ["95元", "100元"], ["95", "100"], []),
    ("unit_integer_invalid", field("integer", bareNumber=False, constraints={"minimum": "95元", "maximum": "100元"}),
     ["95元", "94元", "101元"], [], [("minimum", 2), ("maximum", 3)]),
    ("unit_integer_exact", field("integer", bareNumber=False,
                                 constraints={"minimum": "9223372036854775809元", "maximum": "9223372036854775811元"}),
     ["9223372036854775810元"], ["9223372036854775810"], []),
    ("unit_integer_exact_invalid", field("integer", bareNumber=False,
                                         constraints={"minimum": "9223372036854775809元", "maximum": "9223372036854775811元"}),
     ["9223372036854775810元", "9223372036854775808元", "9223372036854775812元"],
     [], [("minimum", 2), ("maximum", 3)]),
    ("unit_integer_enum_unique", field("integer", bareNumber=False,
                                       constraints={"enum": ["95元", "100元"], "unique": True}),
     ["95元", "95"], [], [("unique", 2)]),
    ("no_group_separator", field(groupChar=""), ["1.5", "1234"], ["1.5", "1234"], []),
    ("mixed_exponent", field(bareNumber=False, constraints={"maximum": 100}),
     ["12E３"], [], [("maximum", 1)]),
]

for kind in ("integer", "number"):
    CASES.extend([
        (kind + "_unit_period", field(kind, bareNumber=False),
         ["Rs. 95", "95 kr.", "￥９5元", "5元"], ["95", "95", "95", "5"], []),
        (kind + "_digit_maximum", field(kind, bareNumber=False, constraints={"maximum": 9}),
         ["￥９5元", "1２", "1٣", "𝟡5", "5"], [], [("maximum", i) for i in range(1, 5)]),
        (kind + "_digit_minimum", field(kind, bareNumber=False, constraints={"minimum": "￥９5元"}),
         ["8", "95"], [], [("minimum", 1)]),
        (kind + "_digit_unique", field(kind, bareNumber=False, constraints={"unique": True}),
         ["￥９5元", "5", "95"], [], [("unique", 3)]),
    ])


def foreign_key(cli, folder, kind, parent, inline):
    # A missing leading nine used to reverse both decisions. Verify the parent
    # actually selected, not just the logical row count of a successful import.
    folder.mkdir()
    resources = []
    for name, value in (("parent", parent), ("child", "￥９5元")):
        if name == "parent":
            schema = {"fields": [field(kind)], "primaryKey": "值"}
        else:
            schema = {"fields": [field(kind, bareNumber=False)], "foreignKeys": [
                {"fields": "值", "reference": {"resource": "parent", "fields": "值"}}
            ]}
        item = {"name": name, "schema": schema}
        if inline:
            item["data"] = [{"值": value}]
        else:
            item.update(encoding="utf-8", path=name + ".csv")
            (folder / item["path"]).write_text("值\n" + value + "\n", encoding="utf-8")
        resources.append(item)
    manifest = folder / "datapackage.json"
    manifest.write_text(json.dumps({"resources": resources}, ensure_ascii=False), encoding="utf-8")
    package = Package(str(manifest))
    row, = package.get_resource("child").read_rows()
    assert row["值"] == 95
    reference_report = package.validate()
    assert reference_report.valid == (parent == "95"), reference_report
    for command in (["validate"] if inline else ["validate", "validate-external"]):
        report = cli_report(cli, command, manifest)
        assert report["ok"] == reference_report.valid, report
        if not report["ok"]:
            error, = report["errors"]
            assert (error["code"], error["resource"], error["row"]) == ("foreign-key", "child", 1), error
            if not inline:
                assert error["source"] == dict(path="child.csv", startLine=2, endLine=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    args = parser.parse_args()
    assert version("frictionless") == "5.21.0", "Install frictionless==5.21.0 to use the pinned oracle"
    failures, exports = [], 0
    with tempfile.TemporaryDirectory() as temp:
        for case in CASES:
            try:
                exports += exercise(args.cli.resolve(), Path(temp) / case[0], case)
            except (AssertionError, ValueError) as error:
                failures.append(case[0])
                print("DIFF", case[0], error)
        for kind in ("integer", "number"):
            for inline in (True, False):
                for parent in ("5", "95"):
                    foreign_key(args.cli.resolve(), Path(temp) / f"{kind}-{inline}-{parent}", kind, parent, inline)
    print("Mixed-digit parent lookup checked in 8 CSV/inline packages.")
    print(f"Frictionless 5.21.0: {len(CASES)} cases, {exports} valid two-way exchanges, "
          f"{len(failures)} difference(s).")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
