"""Reproduce seven date handoff failures with Frictionless 5.21.0 and four CLIs.

After building src/api for release JS, use Python 3.12 and requirements-reference.txt:
    python scripts/test_date_interop.py --binary ./moonfriction --output dates.json
Use --case week-mixed to isolate one format. --cli PATH can target an older build.
"""
import argparse
from datetime import date, datetime, timedelta
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from typing import NamedTuple

from frictionless import Package

from test_native_exchange import HERE, check, reference, write


class Case(NamedTuple):
    name: str
    fmt: str
    dates: list[tuple[str, str]]
    invalid: list[str]


# First values are the original witnesses. The fixed dates guard against changes
# in the receiver itself, including Python's use of 1900 for incomplete weeks.
CASES = [
    Case("capital-e", "%Y-Été-%m-%d", [
        ("2024-été-02-29", "2024-02-29"), ("2000-ÉTÉ-12-03", "2000-12-03")],
        ["2024-Ete-02-29", "2024-e\u0301té-02-29", "2100-été-02-29"]),
    Case("cyrillic", "%Y ГОД %m %d", [
        ("2024 год 02 29", "2024-02-29"), ("2023 Год 03 02", "2023-03-02")],
        ["2023 год 02 29", "2024 гoд 02 29"]),  # Latin o, not Cyrillic о
    Case("letter-sharp-s", "%Y.ß.%m.%d", [
        ("2024.ẞ.02.29", "2024-02-29"), ("2021.ß.01.31", "2021-01-31")],
        ["2024.ss.02.29", "2023.ẞ.02.29"]),
    Case("fold", "%d Ö %Y %m", [
        ("29 ö 2024 02", "2024-02-29"), ("03 Ö 2020 04", "2020-04-03")],
        ["29 o 2024 02", "31 ö 2024 04"]),
    Case("no-weekday", "%U", [
        ("05", "1900-01-01"), ("00", "1900-01-01"), ("53", "1900-01-01")],
        ["54", "-1", "005"]),
    Case("week-mixed", "%G-W%V-%u %W", [
        ("2024-W09-4 11", "1900-03-15"), ("2024-W09-4 12", "1900-03-22"),
        ("2024-W09-4 00", "1900-01-04"), ("2015-W01-2 53", "1901-01-01")],
        ["2024-W09-4 54", "2024-W54-4 11", "2024-W00-4 11", "2024-W09-8 11"]),
    Case("digit-modifier", "%Y-%m-%e", [
        ("2024-02- 9", "2024-02-09"), ("2000-02-29", "2000-02-29")],
        ["2023-02-29", "2024-02- 0", "2024-04-31"]),
]
WEEKS = {"no-weekday", "week-mixed"}
POLICIES = {"default": [], "compat": ["--compat-frictionless"],
            "reference": ["--reference-frictionless"], "strict": ["--strict"]}
DAY_PATH = "./data/days.csv"
KEY = ["id", "day"]


def fixture(root, case, variant):
    # A composite join forces the CLI to use the precise day for each row.
    # The first quoted id makes the next record start on physical line four.
    samples = case.dates
    if variant == "invalid":
        samples = samples[:1] + [(raw, None) for raw in case.invalid]
    ids = ['first,\n"row"', *(f"id-{i}" for i in range(2, len(samples) + 1))]
    tag = dict(name="id", type="string")
    field = dict(name="day", type="date")
    days = dict(name="days", path=DAY_PATH, encoding="utf-8",
                schema=dict(fields=[tag, dict(field, format=case.fmt)]))
    tables = [days]
    data = {DAY_PATH: [[ids[i], raw] for i, (raw, _) in enumerate(samples)]}
    if variant != "invalid":
        tables.insert(0, dict(name="calendar", path="calendar.csv",
                              schema=dict(fields=[tag.copy(), field], primaryKey=KEY)))
        days["schema"]["foreignKeys"] = [dict(fields=KEY, reference=dict(resource="calendar", fields=KEY))]
        parents = [[ids[i], day] for i, (_, day) in enumerate(samples)]
        if variant == "wrong-day":
            parents[1][1] = (date.fromisoformat(parents[1][1]) + timedelta(days=1)).isoformat()
        data["calendar.csv"] = parents
    # Serialize the descriptor with the external producer. Python csv measures
    # physical start/end lines independently of either MoonFriction host.
    resources = Package.from_descriptor(dict(resources=tables)).to_descriptor()["resources"]
    path, payload, spans, records = write(root, dict(resources=resources, data=data))
    check(spans["days"][1]["startLine"] == 4, spans)
    return path, sha256(payload).hexdigest(), spans["days"], records, samples


def read_days(path):
    rows = Package(str(path)).get_resource("days").read_rows()
    return [(r["id"], r["day"]) for r in rows]


def oracle(path, case, variant, samples, records):
    # CPython lacks the C %e directive. First demonstrate the actual reader
    # failure, then use an independent %d descriptor over exactly the same CSV.
    # The raw descriptor always goes to MoonFriction.
    raw_errors = []
    if "%e" in case.fmt:
        errors, _ = reference(path)
        raw_errors = errors
        rejected = [e["row"] for e in errors if e["code"] == "type" and e["field"] == "day"]
        check(rejected == list(range(1, len(samples) + 1)), errors)
        descriptor = json.loads(path.read_bytes())
        descriptor["resources"][-1]["schema"]["fields"][1]["format"] = "%Y-%m-%d"
        path = path.with_name("python-control.json")
        path.write_text(json.dumps(descriptor), encoding="utf-8")

    typed = []
    for (raw, iso), (key, _) in zip(samples, records["days"], strict=True):
        try:
            day = datetime.strptime(raw, case.fmt.replace("%e", "%d")).date()
        except ValueError:
            day = None
        check(day == (date.fromisoformat(iso) if iso else None), (case.name, raw, day, iso))
        typed.append((key, day))
    check(read_days(path) == typed, (case.name, variant, typed))
    errors, counts = reference(path)
    check(counts == {name: len(rows) for name, rows in records.items()}, counts)
    expected = [dict(resource="days", code="type", row=i, field="day")
                for i, (_, day) in enumerate(typed, 1) if day is None]
    if variant == "wrong-day":
        expected.append(dict(resource="days", code="foreign-key", row=2, field="id, day"))
    check(errors == expected, (case.name, variant, errors, expected))
    return typed, errors, raw_errors


def invoke(command, native=False):
    env = {**os.environ, "PATH": ""} if native else None
    p = subprocess.run(command, capture_output=True, env=env, timeout=45)
    try:
        result = json.loads(p.stdout)
    except ValueError:
        result = dict(stdout=p.stdout[:300].decode(errors="replace"),
                      stderr=p.stderr[:300].decode(errors="replace"))
    return p.returncode, result


def diagnostics(items):
    return [{k: e[k] for k in ("resource", "field", "row", "code", "source") if k in e}
            for e in items]


def validate(args, report, entry, path, records, *, portable=False):
    commands = {
        "node": ["node", args.cli, "validate", path],
        "node-external": ["node", args.cli, "validate-external", path, "--memory-mib", "1"],
        "native": [args.binary, "validate", path],
        "native-external": [args.binary, "validate", path, "--external", "--memory-mib", "1"],
    }
    counts = [dict(name=name, rows=len(rows)) for name, rows in records.items()]

    for policy, flags in POLICIES.items():
        if portable and policy != "strict":
            continue
        reject = policy == "strict" and not portable and entry["strict"] == "unsupported"
        expected = entry["errors"]
        if reject:
            expected = [dict(resource="days", field="day", row=0, code="unsupported")]
        notices = [] if reject or portable else entry["warnings"]
        for host, command in commands.items():
            status, result = invoke(command + flags, native=host.startswith("native"))
            report["runs"] += 1
            if (status != int(bool(expected)) or result.get("ok") is not (not expected)
                    or "errors" not in result or diagnostics(result["errors"]) != expected
                    or diagnostics(result.get("warnings", [])) != notices
                    or result.get("warning_count", 0) != len(notices)
                    or (not expected and result.get("resources") != counts)
                    or (host != "node" and not reject and
                        (result.get("complete") is not True or result.get("error_count") != len(expected)))):
                report["mismatches"].append(dict(case=entry["name"], host=host, policy=policy,
                    portable=portable, exit=status, result=result))


def export(args, report, entry, path, case, records, typed, portable):
    dest = path.parent / ("portable" if portable else "ordinary")
    flags = ["--portable-dates"] if portable else []
    status, result = invoke(["node", args.cli, "export", path, dest, *flags])
    report["exports"] += 1
    reject = not portable and case.name in WEEKS
    expected = [dict(resource="days", field="day", row=0, code="unsupported")] if reject else entry["errors"]
    accepted = not expected
    if (status != int(not accepted) or result.get("ok") is not accepted or dest.exists() != accepted
            or diagnostics(result.get("errors", [])) != expected):
        report["mismatches"].append(dict(case=entry["name"], host="export", portable=portable,
                                         exit=status, result=result))
        return
    if not accepted:
        entry[dest.name] = "rejected"
        return
    out = dest / "datapackage.json"
    actual = json.loads(out.read_bytes())["resources"]
    original = json.loads(path.read_bytes())["resources"]
    for after, before in zip(actual, original, strict=True):
        check(after["name"] == before["name"], (after, before))
        for key in ("primaryKey", "foreignKeys"):
            check(after["schema"].get(key) == before["schema"].get(key), (out, key, after))
    if not portable:
        check(actual == original, actual)
        for table in original:
            source = table["path"]
            check((dest / source).read_bytes() == (path.parent / source).read_bytes(), source)
        if "%e" in case.fmt:
            errors, _ = reference(out)
            check(errors == entry["raw_reference_errors"], errors)
            entry["ordinary"] = "C %e preserved, rejected by Frictionless"
            return
    errors, _ = reference(out)
    rows = read_days(out)
    check(not errors and rows == typed, (case.name, portable, rows, typed, errors))
    entry[dest.name] = dict(format=actual[-1]["schema"]["fields"][1].get("format", "default"),
                            days=[day.isoformat() for _, day in rows])
    if portable:
        validate(args, report, entry, out, records, portable=True)


def run_case(args, report, root, case, variant):
    path, digest, spans, records, samples = fixture(root, case, variant)
    typed, errors, raw_errors = oracle(path, case, variant, samples, records)
    for error in errors:
        error["source"] = spans[error["row"] - 1]
    warnings = []
    if case.name in WEEKS:
        warnings = [dict(resource="days", field="day", row=i, code="date-week-ambiguous", source=spans[i - 1])
                    for i, (_, day) in enumerate(typed, 1) if day is not None]
    entry = dict(name=f"{case.name}/{variant}", sha256=digest, format=case.fmt, samples=samples,
                 errors=errors, warnings=warnings, strict="unsupported" if case.name in WEEKS else "same")
    if raw_errors:
        entry.update(raw_reference_errors=raw_errors, reference_control_format="%Y-%m-%d")
    report["cases"].append(entry)
    sources = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    validate(args, report, entry, path, records)
    if variant == "valid":
        export(args, report, entry, path, case, records, typed, False)
    export(args, report, entry, path, case, records, typed, True)
    for file, original in sources.items():
        check(file.read_bytes() == original, ("modified input", file))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--cli", type=Path, default=HERE / "cli.mjs")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case", choices=[case.name for case in CASES])
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.cli = args.cli.resolve(strict=True)
    check(sys.version_info[:2] == (3, 12) and version("frictionless") == "5.21.0",
          "Use Python 3.12 and frictionless==5.21.0")
    report = dict(python=platform.python_version(), system=platform.system(), frictionless=version("frictionless"),
                  node=subprocess.check_output(["node", "--version"]).decode().strip(),
                  native=subprocess.check_output([args.binary, "--version"]).decode().strip(),
                  hosts=["node", "node-external", "native", "native-external"],
                  policies=POLICIES, cases=[], mismatches=[], runs=0, exports=0)
    for case in CASES:
        if args.case and case.name != args.case:
            continue
        for variant in ("valid", "invalid", "wrong-day"):
            with tempfile.TemporaryDirectory() as folder:
                run_case(args, report, Path(folder), case, variant)
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(packages=len(report["cases"]), runs=report["runs"], exports=report["exports"],
                          mismatches=len(report["mismatches"]), first=report["mismatches"][:1])))
    return int(bool(report["mismatches"]))


if __name__ == "__main__":
    raise SystemExit(main())
