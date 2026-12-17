"""Compare Table Schema temporal formats with strptime and Frictionless 5.21.0.

Run after a release JS build with scripts/requirements-reference.txt installed.
Exercise explicit patterns and default ISO clocks. Sub-microsecond clocks
are checked separately using rational arithmetic, not Python time truncation.
"""
import argparse
import csv
from datetime import datetime
from fractions import Fraction
import json
import locale
from pathlib import Path
import subprocess
import tempfile

import frictionless


ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("monday_weeks", "date", "%Y %W %w", {"unique": True}, [
        "2024 53 3", "2025 00 3", "2024 00 1", "2024 01 1", "2023 00 1", "2024 54 2",
    ]),
    ("sunday_weeks", "date", "%Y %U %w", {"unique": True}, [
        "2023 53 1", "2024 00 1", "2024 00 0", "2023 53 0", "2024 54 0",
    ]),
    ("iso_clocks", "time", "default", {"unique": True}, [
        "12:00:00Z", "20:00:00+08:00", "12:00:00", "00:15:00+08:00", "16:15:00Z",
        "23:45:00-01:00", "00:45:00Z", "12:30:00.123456-04:30", "12:00:00+25:00",
        "12:00:00+08:60", "12:00:00Zx", "12:00:00.Z", "12:00:61Z",
    ]),
    ("iso_limits", "time", "default", {"minimum":"00:00:00Z", "maximum":"23:59:59.999999Z"}, [
        "00:00:00+01:00", "08:00:00+08:00", "19:59:59.999999-04:00", "23:59:59-01:00",
    ]),
    ("iso_enum", "time", "default", {"enum":["12:00:00Z"]}, ["20:00:00+08:00", "12:00:00-01:00"]),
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
    if fmt == "default" and kind == "time":
        # An absent offset is distinct from UTC. Do not attach a date and
        # wrap the clock modulo 24 before comparing different UTC offsets.
        suffix = "%z" if any(c in raw for c in "Z+-") else ""
        fmt = "%H:%M:%S" + (".%f" if "." in raw else "") + suffix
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


def check_midnight_join(root, cli):
    # A single date attached to both sides lets datetime compare signed UTC
    # displacements without folding them into a 24-hour clock.
    left = ["00:15:00+08:00", "23:45:00-01:00"]
    equivalents = ["01:15:00+09:00", "22:45:00-02:00"]
    wrapped = ["16:15:00Z", "00:45:00Z"]
    instants = lambda values: [datetime.strptime(v, "%H:%M:%S%z") for v in values]
    assert instants(left) == instants(equivalents)
    assert set(instants(left)).isdisjoint(instants(wrapped))
    parent = dict(name="dates", path="dates.csv", schema=dict(
        fields=[dict(name="t", type="time")], primaryKey=["t"]))
    child = dict(name="visits", path="visits.csv", schema=dict(
        fields=[dict(name="t", type="time", format="%H:%M:%S%z")],
        foreignKeys=[dict(fields=["t"], reference=dict(resource="dates", fields=["t"]))]))
    path = root / "midnight.json"
    path.write_text(json.dumps(dict(resources=[parent, child])), encoding="utf-8")
    for label, parents, children, codes in [
        ("mixed", left, equivalents, []),
        ("wrapped", left, wrapped, ["foreign-key", "foreign-key"]),
        ("duplicate", left + equivalents, equivalents, ["primary-key-duplicate"] * 2),
    ]:
        for item, values in ((parent, parents), (child, children)):
            (root / item["path"]).write_text("t\n" + "\n".join(values) + "\n", encoding="utf-8")
        reference = frictionless.Package(str(path)).validate().to_descriptor()
        actual = [error["type"] for task in reference["tasks"] for error in task["errors"]]
        assert actual == [s.replace("primary-key-duplicate", "primary-key") for s in codes], actual
        for command in ("validate", "validate-external"):
            p = subprocess.run(["node", str(cli), command, str(path)], capture_output=True, text=True)
            assert p.returncode == int(bool(codes)), (command, label, p.stderr)
            assert [e["code"] for e in json.loads(p.stdout)["errors"]] == codes, (command, label)
        if not codes:
            target = root / "preserved"
            subprocess.run(["node", str(cli), "export", str(path), str(target)],
                           capture_output=True, check=True)
            for item in (parent, child):
                assert (target / item["path"]).read_bytes() == (root / item["path"]).read_bytes()
            assert frictionless.Package(str(target / "datapackage.json")).validate().valid
    print("Mixed ISO and %z keys checked before and after midnight, including byte-preserving export")


def check_precision(root, cli):
    # Rational seconds relative to local midnight. Include the edges of
    # the UTC day, duplicate instants with different offsets and intervals
    # one digit apart beyond datetime.time resolution.
    samples = []
    for hour, minute, zone in [(0, 0, 60), (1, 0, 120), (0, 0, 0), (8, 0, 480),
                               (23, 59, -60), (22, 59, -120), (23, 59, 0)]:
        for fraction in ("0", "000000001", "000000002", "123456", "123456001", "999999999999999999"):
            clock = f"{hour:02d}:{minute:02d}:59.{fraction}"
            suffix = "Z" if zone == 0 else f"{zone // 60:+03d}:00"
            seconds = (hour * 60 + minute - zone) * 60 + 59 + Fraction(int(fraction), 10**len(fraction))
            samples.append((clock + suffix, seconds))
    lo = next(pair for pair in samples if pair[0] == "00:00:59.000000002Z")
    hi = next(pair for pair in samples if pair[0] == "23:59:59.123456001Z")
    rules = {"unique": True, "minimum": lo[0], "maximum": hi[0]}
    field = {"name": "t", "type": "time", "constraints": rules}
    resource = {"name": "precision", "path": "precision.csv", "schema": {"fields": [field]}}
    path = root / "precision.json"
    path.write_text(json.dumps({"resources":[resource]}), encoding="utf-8")
    (root / "precision.csv").write_text("t\n" + "".join(raw+"\n" for raw, _ in samples), encoding="utf-8")
    expected, seen = [], set()
    for i, (_, value) in enumerate(samples, 1):
        if value in seen:
            expected.append((i, "unique"))
        seen.add(value)
        if value < lo[1]:
            expected.append((i, "minimum"))
        if value > hi[1]:
            expected.append((i, "maximum"))
    for mode in (["validate"], ["validate-external", "--memory-mib", "1"]):
        run = subprocess.run(["node", str(cli), mode[0], str(path), *mode[1:]], capture_output=True, text=True)
        assert run.returncode == 1, (run.stdout, run.stderr)
        actual = [(e["row"], e["code"]) for e in json.loads(run.stdout)["errors"]]
        assert sorted(actual) == sorted(expected), (mode, actual, expected)
    print(f"{len(samples)} exact offset times checked against Fraction in both CLI modes")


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
        check_precision(Path(directory), cli)
        check_midnight_join(Path(directory), cli)
        total = sum(len(values) for _, _, _, _, values in CASES)
        print(f"{total} temporal rows in {len(CASES)} resources, {len(expected)} matching diagnostics; 6 fractional-offset rows against datetime")


if __name__ == "__main__":
    main()
