"""Compare explicit Table Schema temporal formats with strptime and Frictionless 5.21.0.

Run after a release JS build with scripts/requirements-reference.txt installed.
Only the supported C-locale directives, ASCII literal case folding, and explicit
patterns are exercised. Default and "any" use their separate wire grammars.
"""
import argparse
import csv
from datetime import datetime
import json
import locale
from pathlib import Path
import subprocess
import tempfile

import frictionless


ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("years", "date", "%Y年%m月%d日", {"unique": True}, [
        "２０２４年02月2９日", "𝟚𝟘𝟚𝟜年2月29日", "٢٠٢٣年02月29日",
        "2024年０２月29日", "2024年02月0９日", "²024年02月29日",
    ]),
    ("month", "date", "%Y年%m月", {"minimum": "2024年1月"}, [
        "２０２４年02月", "2023年12月", "2024年13月",
    ]),
    ("default_year", "date", "%m/%d", {}, ["2/28", "2/29", "3/1", "13/1"]),
    ("midnight", "datetime", "%Y-%m-%d", {"maximum": "2024-02-29"}, [
        "2024-02-29", "2024-03-01", "2023-02-29",
    ]),
    ("hours", "datetime", "At %Y年%m月%d日 %H时", {"unique": True}, [
        "at 2024年2月29日 7时", "AT ２０２４年02月2９日 0７时", "Ax 2024年02月29日 07时",
        "at 2024年02月29日 24时",
    ]),
    ("literal", "datetime", "%Y-%m-%dT%H:%M:%SZ", {"unique": True}, [
        "2024-02-29t11:13:05z", "2024-02-29T11:13:05Z", "2024-02-29x11:13:05z",
    ]),
    ("meridiem", "time", "%I:%M", {"maximum": "01:00"}, ["12:00", "1:00", "2:00", "13:00"]),
    ("clock", "time", "%M:%S", {"minimum": "5:01"}, ["５:0١", "04:59", "５９:0", "05:60"]),
    ("offsets", "time", "%H:%M:%S%z", {"unique": True}, [
        "13:20:15+08:00", "05:20:15Z", "00:20:15+08:00", "16:20:15Z",
        "23:00:00-02:00", "01:00:00Z", "00:00:00+08:64", "12:00:00z",
        "01:00:00+٠١:0٠", "00:00:00Z", "12:00:00+01:０0",
    ]),
    ("bounds", "time", "%H:%M:%S%z",
     {"minimum": "00:10:00+01:00", "maximum": "23:30:00-01:00"}, [
        "00:00:00+02:00", "00:10:00+01:00", "00:00:00Z", "23:30:00-01:00", "23:59:00-02:00",
    ]),
    ("members", "time", "%H:%M:%S%z", {"enum": ["00:10:00+01:00", "02:00:00+00:00"]}, [
        "00:20:00+01:10", "03:00:00+01:00", "23:10:00Z",
    ]),
]


def parse(kind, fmt, raw):
    value = datetime.strptime(raw, fmt)
    if kind == "date":
        return value.date()
    if kind == "time":
        return value.timetz()
    return value


def expected_rows(name, kind, fmt, constraints, values):
    errors = []
    seen = set()
    for row, raw in enumerate(values, 1):
        try:
            value = parse(kind, fmt, raw)
        except ValueError:
            errors.append((name, row, "type"))
            continue
        for rule, bound in constraints.items():
            failed = False
            if rule == "unique":
                failed = value in seen
                seen.add(value)
            elif rule == "minimum":
                failed = value < parse(kind, fmt, bound)
            elif rule == "maximum":
                failed = value > parse(kind, fmt, bound)
            elif rule == "enum":
                failed = value not in [parse(kind, fmt, item) for item in bound]
            if failed:
                errors.append((name, row, rule))
    return errors


def write_package(root, valid_only=False):
    resources = []
    expected = []
    for name, kind, fmt, constraints, values in CASES:
        field = {"name": "value", "type": kind, "format": fmt, "constraints": constraints}
        resources.append({"name": name, "path": name + ".csv", "schema": {"fields": [field]}})
        errors = expected_rows(name, kind, fmt, constraints, values)
        invalid_rows = {row for _, row, _ in errors}
        with (root / (name + ".csv")).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["value"])
            writer.writerows([value] for row, value in enumerate(values, 1)
                             if not valid_only or row not in invalid_rows)
        if not valid_only:
            expected.extend(errors)
    manifest = root / "datapackage.json"
    manifest.write_text(json.dumps({"resources": resources}, ensure_ascii=False), encoding="utf-8")
    return manifest, sorted(expected)


def reference_errors(path):
    report = frictionless.Package(str(path)).validate().to_descriptor()
    assert not report["errors"], report["errors"]
    errors = []
    for task in report["tasks"]:
        for error in task["errors"]:
            code = error["type"].removesuffix("-error")
            if code == "constraint":
                code = next(rule for rule in ("minimum", "maximum", "enum") if f'"{rule}"' in error["message"])
            errors.append((task["name"], error["rowNumber"] - 1, code))
    return sorted(errors)


def check_fractional_offsets(root, cli):
    # CPython 3.9's time comparison loses fractional offset seconds in some
    # unequal-zone comparisons. Anchoring to the same date gives an independent
    # exact UTC timeline via datetime arithmetic, including either side of midnight.
    fmt = "%H:%M:%S.%f%z"
    values = [
        "00:00:00.0+00:00:00.5", "00:00:01.0+00:00:01.5",
        "23:59:59.5Z", "23:59:59.999999-00:00:00.000001",
        "23:59:58.0-00:00:02", "00:00:00.0Z",
    ]
    field = {"name": "value", "type": "time", "format": fmt, "constraints": {"unique": True}}
    resource = {"name": "fractions", "path": "fractions.csv", "schema": {"fields": [field]}}
    (root / "fractions.csv").write_text("value\n" + "\n".join(values) + "\n", encoding="utf-8")
    path = root / "fractions.json"
    path.write_text(json.dumps({"resources": [resource]}), encoding="utf-8")
    expected = expected_rows("fractions", "datetime", fmt, field["constraints"], values)
    assert [row for _, row, _ in expected] == [2, 5]
    run = subprocess.run(["node", str(cli), "validate", str(path)], capture_output=True, text=True)
    assert run.returncode == 1, (run.stdout, run.stderr)
    actual = [(e["resource"], e["row"], e["code"]) for e in json.loads(run.stdout)["errors"]]
    assert actual == expected, (actual, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    cli = parser.parse_args().cli.resolve()
    locale.setlocale(locale.LC_TIME, "C")
    with tempfile.TemporaryDirectory() as directory:
        path, expected = write_package(Path(directory))
        reference = reference_errors(path)
        assert reference == expected, (reference, expected)
        for command in (["validate"], ["validate-external", "--memory-mib", "1"]):
            run = subprocess.run(["node", str(cli), command[0], str(path), *command[1:]],
                                 capture_output=True, text=True)
            assert run.returncode == 1, (command, run.stdout, run.stderr)
            result = json.loads(run.stdout)
            actual = sorted((e["resource"], e["row"], e["code"]) for e in result["errors"])
            assert not result["ok"] and actual == expected, (command, actual, expected)
        path, _ = write_package(Path(directory), valid_only=True)
        assert not reference_errors(path)
        destination = Path(directory) / "exported"
        subprocess.run(["node", str(cli), "export", str(path), str(destination)],
                       check=True, capture_output=True, text=True)
        assert not reference_errors(destination / "datapackage.json")
        for resource in json.loads(path.read_text(encoding="utf-8"))["resources"]:
            csv_path = resource["path"]
            assert (destination / csv_path).read_bytes() == (path.parent / csv_path).read_bytes()
        check_fractional_offsets(Path(directory), cli)
        total = sum(len(values) for _, _, _, _, values in CASES)
        print(f"{total} temporal rows in {len(CASES)} resources, {len(expected)} matching diagnostics; 6 fractional-offset rows against datetime")


if __name__ == "__main__":
    main()
