"""Replay the 0.45.9 business-pattern review with real Frictionless 5.21.0.

Build the release JS API and install scripts/requirements-reference.txt in Python 3.12.
python scripts/test_business_patterns.py --binary ./moonfriction --output business.json
"""
import argparse
import csv
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess
import tempfile

from test_pattern_interop import CLI, classify, descriptor, invoke, observe, require


# 1 = accepted, 0 = row constraint error. Check each reference result against
# literal witnesses too, so a changed upstream rule cannot move both targets.
RULES = [
    (r"(?=.{3}$)[A-Z0-9]+", ["A12", "A1", "A123", "A-2"], "1000"),
    (r"(?!000)[0-9]{3}", ["012", "000", "010", "0012"], "1010"),
    (r"([A-Z]{2})-\1", ["AB-AB", "AB-AC", "ZZ-ZZ", "AB-ab"], "1010"),
    (r"(?i:ab)", ["AB", "ab", "aB", "ac"], "1110"),
    (r"(?i:ab)-X", ["aB-X", "AB-x", "ac-X"], "100"),
    (r"\bABC\b", ["ABC", "ABCD", "AABC"], "100"),
    (r"ABC\b.", ["ABC!", "ABC_", "ABC中", "ABC😀"], "1001"),
    (r"a++", ["a", "aaa", "a!"], "110"),
    (r"a++a", ["aa", "aaa", "a"], "000"),
    (r"a+a", ["aa", "aaa", "a"], "110"),
    # Frictionless applies ^ and $ without grouping the alternation. Its final
    # $ also allows a single LF, unlike the exported Python target below.
    (r"AB|CD", ["AB1", "XCD", "CD!", "AB", "CD", "CD\n"], "100111"),
    (r"[A-Z]{2}", ["AB\n", "AB!", "AB", "AB\r\n", "AB\n\n"], "10100"),
]

# E20: the first ] closes Python's class. The second ] is repeated twice.
# XML instead reads a subtraction excluding I and O, then repeats that set.
CODE = r"[A-Z-[IO]]{2}\d{2}"
VALUES = ["AB05", "AD14", "AB０５", "IO05", "AI05", "AB05\n", "A]]05", "AB5"]
PYTHON = "00000010"
XSD = "11100000"


def write_rows(path, values):
    with path.open("w", encoding="utf8", newline="") as stream:
        csv.writer(stream, quoting=csv.QUOTE_ALL).writerows([["x"], *[[v] for v in values]])


def compare(root, commands, report, pattern, values, expected, *, xsd=None):
    path = descriptor(root, dict(type="string", constraints=dict(pattern=pattern)))
    write_rows(root / "sales.csv", values)
    size = len(values)
    oracle, _ = observe(path, size, None)
    require(oracle == expected, (pattern, values, expected, oracle))
    case = dict(pattern=pattern, values=values, expected=expected, frictionless=oracle, results={})
    report["cases"].append(case)
    modes = {"python": (["--pattern-mode", "python"], oracle, [])}
    if xsd is not None:
        different = [i for i, (a, b) in enumerate(zip(oracle, xsd, strict=True), 1) if a != b]
        modes["default"] = ([], xsd, different)
        modes["xsd"] = (["--pattern-mode", "xsd"], xsd, [])
    for mode, (flags, target, rows) in modes.items():
        for host, command in commands.items():
            result = invoke(command, flags, size, report)
            actual = classify(result, size)
            warnings = result.get("warnings", [])
            case["results"][host + "-" + mode] = dict(verdict=actual, warnings=warnings)
            notices = [(e["resource"], e["field"], e["row"]) for e in warnings]
            if (actual != target or notices != [("sales", "x", i) for i in rows]
                    or any(e["code"] not in ("pattern-dialect", "pattern-interop") for e in warnings)
                    or result.get("warning_count", 0) != len(rows)):
                report["mismatches"].append(dict(pattern=pattern, mode=mode, host=host,
                                                 expected=target, warning_rows=rows, result=result))


def export_codes(root, cli, report):
    path = root / "datapackage.json"
    original = path.read_bytes()
    # Export validates the source first. Introduce invalid rows only in the
    # delivered copy after checking the actual exported data.
    write_rows(root / "sales.csv", VALUES[:3])
    destination = root / "converted"
    subprocess.run(["node", cli, "export", path, destination, "--python-patterns"],
                   check=True, capture_output=True, timeout=30)
    require(path.read_bytes() == original, "export mutated the source descriptor")
    copy = destination / "datapackage.json"
    resource = json.loads(copy.read_bytes())["resources"][0]
    rule = resource["schema"]["fields"][0]["constraints"]["pattern"]
    require(rule != CODE, rule)
    with (destination / resource["path"]).open(encoding="utf8", newline="") as stream:
        require(list(csv.reader(stream)) == [["x"], *[[v] for v in VALUES[:3]]], resource)
    require(observe(copy, 3, None)[0] == "111", rule)
    write_rows(destination / resource["path"], VALUES)
    received, _ = observe(copy, len(VALUES), None)
    report["export"] = dict(pattern=rule, values=VALUES, expected=XSD, frictionless=received)
    require(received == XSD, report["export"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cli", type=Path, default=CLI)
    args = parser.parse_args()
    require(version("frictionless") == "5.21.0", version("frictionless"))
    binary = args.binary.resolve()
    cli = args.cli.resolve()
    report = dict(frictionless=version("frictionless"), python=platform.python_version(),
                  system=platform.platform(), node=subprocess.check_output(["node", "-v"]).decode().strip(),
                  binary_sha256=sha256(binary.read_bytes()).hexdigest(), cases=[], mismatches=[], runs=0)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "datapackage.json"
        commands = {"native": [binary, "validate", path], "node": ["node", cli, "validate", path]}
        for rule, values, expected in RULES:
            compare(root, commands, report, rule, values, expected)
        # Also pin exit 0 plus a warning on a clean single-row package.
        compare(root, commands, report, CODE, ["AB05"], "0", xsd="1")
        compare(root, commands, report, CODE, VALUES, PYTHON, xsd=XSD)
        export_codes(root, cli, report)
    summary = dict(patterns=len({c["pattern"] for c in report["cases"]}), packages=len(report["cases"]),
                   cells=sum(len(c["values"]) for c in report["cases"]),
                   runs=report["runs"], export_cells=len(VALUES), mismatches=len(report["mismatches"]))
    report["summary"] = summary
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(summary))
    if report["mismatches"]:
        raise SystemExit(f"See {args.output} for unexpected results")


if __name__ == "__main__":
    main()
