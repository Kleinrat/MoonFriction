"""Exercise reconcile's SARIF output through the public CLI, from a consumer's cwd."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/cli.mjs"


def reconcile(directory, master, detail, *options):
    return subprocess.run(
        ["node", str(CLI), "reconcile", str(master), str(detail), *options],
        cwd=directory, capture_output=True, encoding="utf-8",
    )


def source(location):
    physical = location["physicalLocation"]
    region = physical["region"]
    return (physical["artifactLocation"]["uri"], region["startLine"],
            region.get("endLine", region["startLine"]))


def findings(command, status, validator):
    assert command.returncode == status, (command.returncode, command.stderr, command.stdout)
    log = json.loads(command.stdout)
    if validator is not None:
        validator.validate(log)
    assert log["version"] == "2.1.0"
    run, = log["runs"]
    driver = run["tool"]["driver"]
    assert driver["name"].strip()
    rule_ids = [rule["id"] for rule in driver["rules"]]
    assert len(set(rule_ids)) == len(rule_ids)
    found = Counter()
    for result in run["results"]:
        rule = result["ruleId"]
        assert rule in rule_ids
        if "ruleIndex" in result:
            index = result["ruleIndex"]
            assert 0 <= index < len(rule_ids) and rule_ids[index] == rule
        level = "note" if rule == "reconcile.unused_master_keys" else "error"
        assert result["level"] == level and result["message"]["text"].strip(), result
        primary, = result["locations"]
        related = tuple(sorted(source(loc) for loc in result.get("relatedLocations", [])))
        found[rule, source(primary), related] += 1
    return found


def iana_case(validator):
    directory = ROOT / "examples/iana-tzdb"
    master, detail = "countries.csv", "memberships.csv"
    with (directory / master).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        country_lines = {row["country"]: reader.line_num for row in reader}
    with (directory / detail).open(encoding="utf-8-sig", newline="") as stream:
        members = [row["country"] for row in csv.DictReader(stream)]
    assert len(country_lines) == 249 and len(members) == 423
    assert all(country in country_lines for country in members)
    referenced = set(members)
    unused = {code: line for code, line in country_lines.items() if code not in referenced}
    assert unused == {"BV": 35, "HM": 97}

    keys = ["--key", "country", "country"]
    original = reconcile(directory, master, detail, *keys)
    assert original.returncode == 0, original.stderr
    report = json.loads(original.stdout)["report"]
    assert (report["master_rows"], report["detail_rows"], report["matched"]) == (249, 423, 423)
    command = reconcile(directory, master, detail, *keys, "--format", "sarif", "--max-examples", "0")
    expected = Counter(("reconcile.unused_master_keys", (master, line, line), ()) for line in unused.values())
    assert findings(command, 0, validator) == expected


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows(rows)


def multiline_case(directory, validator):
    master = Path("master #%") / "核对 表.csv"
    detail = Path("detail #%") / master.name
    (directory / master.parent).mkdir()
    (directory / detail.parent).mkdir()
    write_csv(directory / master, [
        ["id", "memo"], ["01", "first\nline"], ["01", "second\nline"],
        ["", "blank"], ["unused", "spare"], ["ok", ""],
    ])
    write_csv(directory / detail, [
        ["ref", "memo"], [" 01 ", "two\nlines"], ["", "blank"],
        ["ok", "matched"], ["unknown", ""], ["unknown", ""],
    ])
    # Same basename on both sides. Fragments, whitespace, percent and Unicode need URI escaping.
    m, d = quote(master.as_posix()), quote(detail.as_posix())
    expected = Counter([
        ("reconcile.duplicate_master", (m, 4, 5), ((m, 2, 3),)),
        ("reconcile.empty_master", (m, 6, 6), ()),
        ("reconcile.unused_master_keys", (m, 7, 7), ()),
        ("reconcile.ambiguous_reference", (d, 2, 3), ((m, 2, 3), (m, 4, 5))),
        ("reconcile.empty_reference", (d, 4, 4), ()),
        ("reconcile.missing_reference", (d, 6, 6), ()),
        ("reconcile.missing_reference", (d, 7, 7), ()),
    ])
    options = ["--key", "id", "ref", "--trim-keys", "--format", "sarif"]
    for limit in ["0", "1"]:
        command = reconcile(directory, master, detail, *options, "--max-examples", limit)
        actual = findings(command, 1, validator)
        assert actual == expected, (expected - actual, actual - expected)

    write_csv(directory / master, [["id"], ["001"]])
    write_csv(directory / detail, [["ref"], ["001"]])
    clean = reconcile(directory, master, detail, *options)
    assert not findings(clean, 0, validator)

    (directory / detail).write_text('ref\n001\n"unfinished', encoding="utf-8")
    for invalid in [detail, "absent.csv"]:
        command = reconcile(directory, master, invalid, *options)
        assert command.returncode == 2, (command.returncode, command.stderr)
        assert command.stdout == "" and command.stderr.strip(), (command.stdout, command.stderr)


def stress_case(directory):
    count = 50_000
    master, detail = "stress-master.csv", "stress-detail.csv"
    (directory / master).write_text("id\nok\n", encoding="utf-8")
    (directory / detail).write_text("ref\nok\n" + "missing\n" * count, encoding="utf-8")
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as log:
        command = subprocess.run(
            ["node", "--max-old-space-size=96", str(CLI), "reconcile", master, detail,
             "--key", "id", "ref", "--format", "sarif", "--max-examples", "0"],
            cwd=directory, stdout=log, stderr=subprocess.PIPE, encoding="utf-8",
        )
        assert command.returncode == 1, (command.returncode, command.stderr)
        log.seek(0)
        run, = json.load(log)["runs"]
    results = run["results"]
    assert len(results) == count, len(results)
    for line, finding in enumerate(results, 3):
        assert finding["ruleId"] == "reconcile.missing_reference", (line, finding["ruleId"])
        primary, = finding["locations"]
        assert source(primary) == (detail, line, line), (line, source(primary))
    print(f"SARIF stress: {count:,} complete, distinct source lines under a 96 MiB Node old-space limit.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path, help="Validate the small fixture logs using jsonschema")
    parser.add_argument("--stress", action="store_true", help="Check 50,000 findings with a bounded Node heap")
    args = parser.parse_args()
    validator = None
    if args.schema:
        from jsonschema.validators import validator_for
        schema = json.loads(args.schema.read_text(encoding="utf-8"))
        validator_type = validator_for(schema)
        validator_type.check_schema(schema)
        validator = validator_type(schema)

    iana_case(validator)
    with tempfile.TemporaryDirectory() as directory:
        multiline_case(Path(directory), validator)
        if args.stress:
            stress_case(Path(directory))
    print("SARIF: 423 IANA matches, BV/HM notes at lines 35/97, six rules, URI and multiline locations, and exit codes passed.")


if __name__ == "__main__":
    main()
