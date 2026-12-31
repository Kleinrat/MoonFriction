"""Replay the 0.46.0 count, nesting and Python group counterexamples.

Build the release JS API and use CPython 3.12 with the test dependencies:
python -m pip install -r scripts/requirements-reference.txt xmlschema==4.2.0 elementpath==5.1.4
python scripts/test_pattern_limits.py --binary ./moonfriction --output pattern-limits.json
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from xml.etree.ElementTree import Element
from xml.sax.saxutils import quoteattr

import xmlschema

from test_business_patterns import write_rows
from test_pattern_interop import CLI, MODES, descriptor, invoke, observe, require


# Literal witnesses in XML Schema 1.0 and Frictionless 5.21.0 order.
# 1 = accepted, 0 = value mismatch, E = rule compilation failed. Empty cells
# are strings here (missingValues=[]). Python permits one trailing LF.
CASES = [
    ("a{0,65537}", ["", "a", "a" * 65537, "a" * 65538, "a\n", "b"], "111000", "111010"),
    (".{0,100000}", ["OK", "a\nb", "a" * 99999 + "🙂", "a" * 100000 + "🙂", "OK\n"],
     "10100", "10101"),
    ("[0-9]{1,100000}", ["1234", "1" * 100000, "1" * 100001, "12B", "", "２"],
     "110000", "110000"),
    ("(" * 65 + "a" + ")" * 65, ["a", "a\n", "b"], "100", "110"),
    ("(" * 80 + "🙂" + ")" * 80, ["🙂", "🙂🙂", "x"], "100", "100"),
    ("(xy|z){2,70000}!", ["zxy!", "z!", "zxyy!", "xyxy!", "zz!"], "10011", "10011"),
    ("(x?){70000}Z", ["Z", "xZ", "xxZ", "yZ"], "1110", "1110"),
    # Clean packages also exercise success exit codes on both hosts.
    ("[0-9]{1,100000}", ["1234"], "1", "1"),
    (r"(?P<id>[A-Z]{2})-(?P=id)", ["AB-AB", "AB-CD", "XY-XY", "AA-A"], "E", "1010"),
    (r"(?P<键>.)-(?P=键)", ["中-中", "A-A", "🙂-🙂", "🙂-x"], "E", "1110"),
    (r"AB(?<=AB)[0-9]{2}", ["AB01", "AB12X", "AB12"], "E", "101"),
    (r".(?<=甲|🙂)X", ["甲X", "🙂X", "乙X", "XX"], "E", "1100"),
    (r"[A-Z]{2}(?<!AB)[0-9]", ["AB1", "AC2", "XY3", "XY"], "E", "0110"),
    (r"([A-Z])?(?(1)[0-9]{2}|X)", ["A12", "X", "AX", "12", "B1"], "E", "11000"),
    (r"(?P<a>A)?(?(a)B|C)", ["AB", "C", "AC", "B"], "E", "1100"),
    (r"(?s:A.B)", ["A\nB", "A🙂B", "AB", "A\n\nB"], "E", "1100"),
    (r"(?m:^A$\n^B$)", ["A\nB", "A\nC", "BA\nB", "AB"], "E", "1000"),
    (r"(?a:\w+)-\w+", ["AZ-甲", "é-Ω", "_-2", "中-2"], "E", "1010"),
    (r"(?ai:[a-z]+)", ["K", "K", "ſ", "s"], "E", "1001"),
    (r"(?a:(?u:\w+)-\w+)", ["甲-A", "甲-甲", "é-_", "🙂-A"], "E", "1010"),
    (r"(?x: A [ ] B \# )", ["A B#", "AB#", "A B", "A  B#"], "E", "1000"),
    (r"(?>A+)B", ["AAB", "AB"], "E", "11"),
    # The first branch commits at A. Ordinary alternation can retry AB.
    (r"(?>A|AB)C", ["AC", "ABC", "BC"], "E", "100"),
    (r"(A|AB)C", ["AC", "ABC", "BC"], "110", "110"),
    # Upstream compilation errors are not row-level verdicts.
    ("a{65537,65536}", ["a"], "E", "E"),
    (r"(?P=missing)", ["A"], "E", "E"),
    (r"(?<=A+)B", ["AB"], "E", "E"),
    (r"(?i)abc", ["AbC"], "E", "E"),
]


def xml_verdict(pattern, values):
    schema = (
        '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
        '<xs:element name="x"><xs:simpleType><xs:restriction base="xs:string">'
        f'<xs:pattern value={quoteattr(pattern)}/>'
        '</xs:restriction></xs:simpleType></xs:element></xs:schema>'
    )
    try:
        validator = xmlschema.XMLSchema10(schema)
    except xmlschema.XMLSchemaParseError:
        return "E"
    verdict = []
    element = Element("x")
    for value in values:
        element.text = value
        verdict.append("1" if validator.is_valid(element) else "0")
    return "".join(verdict)


def sample(value):
    if len(value) <= 80:
        return value
    return dict(length=len(value), head=value[:8], tail=value[-8:],
                sha256=sha256(value.encode("utf8")).hexdigest())


def fingerprints(root):
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in root.iterdir()}


def replay(root, commands, report, pattern, values, xsd, python):
    path = descriptor(root, dict(type="string", constraints=dict(pattern=pattern)))
    write_rows(root / "sales.csv", values)
    original = fingerprints(root)
    xml = xml_verdict(pattern, values)
    oracle, error = observe(path, len(values), "E" if python == "E" else None)
    require((xml, oracle or "E") == (xsd, python), (pattern, xml, oracle, error, xsd, python))
    require(fingerprints(root) == original, ("reference changed package", pattern))
    case = dict(pattern=pattern, values=list(map(sample, values)), files=original,
                xmlschema=xml, frictionless=oracle, exception=error, results={})
    report["cases"].append(case)

    # Quoted fields may span physical lines. Logical row numbers start at 1.
    lines = {}
    start = 2
    for row, value in enumerate(values, 1):
        end = start + value.count("\n")
        lines[row] = dict(path="sales.csv", startLine=start, endLine=end)
        start = end + 1

    def diagnostic(code, row):
        return (code, "sales", "x", row, lines.get(row))

    def events(items):
        return [(e["code"], e["resource"], e["field"], e["row"], e.get("source")) for e in items]

    differences = []
    if xml != "E" and oracle is not None:
        differences = [diagnostic("pattern-dialect", row)
                       for row, (a, b) in enumerate(zip(xml, oracle, strict=True), 1) if a != b]
    for mode, flags in MODES.items():
        expected = (oracle or "E") if mode in ("python", "reference") else xml
        errors = [diagnostic("descriptor", 0)] if expected == "E" else [
            diagnostic("pattern", i) for i, bit in enumerate(expected, 1) if bit == "0"
        ]
        warnings = differences if mode == "default" else []
        for host, command in commands.items():
            result = invoke(command, flags, len(values), report)
            require(fingerprints(root) == original, ("changed package", pattern, host, mode))
            actual = events(result["errors"])
            notices = events(result.get("warnings", []))
            case["results"][host + "-" + mode] = dict(errors=actual, warnings=notices)
            if actual != errors or notices != warnings or result.get("warning_count", 0) != len(warnings):
                report["mismatches"].append(dict(pattern=pattern, host=host, mode=mode,
                                                 expected=errors, warnings=warnings, result=result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cli", type=Path, default=CLI)
    args = parser.parse_args()
    require(sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12), sys.version)
    for name, pin in [("frictionless", "5.21.0"), ("xmlschema", "4.2.0"), ("elementpath", "5.1.4")]:
        require(version(name) == pin, (name, version(name), pin))
    binary = args.binary.resolve()
    cli = args.cli.resolve()
    report = dict(python=platform.python_version(), system=platform.platform(),
                  node=subprocess.check_output(["node", "-v"]).decode().strip(),
                  frictionless=version("frictionless"), xmlschema=version("xmlschema"),
                  elementpath=version("elementpath"), binary_sha256=sha256(binary.read_bytes()).hexdigest(),
                  cli_sha256=sha256(cli.read_bytes()).hexdigest(), policies=MODES,
                  runs=0, cases=[], mismatches=[])
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "datapackage.json"
        commands = {"native": [binary, "validate", path], "node": ["node", cli, "validate", path]}
        for case in CASES:
            replay(root, commands, report, *case)
    summary = dict(patterns=len({c["pattern"] for c in report["cases"]}), packages=len(report["cases"]),
                   cells=sum(len(c["values"]) for c in report["cases"]), runs=report["runs"],
                   mismatches=len(report["mismatches"]), xmlschema=report["xmlschema"],
                   elementpath=report["elementpath"], binary_sha256=report["binary_sha256"])
    report["summary"] = summary
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(summary))
    if report["mismatches"]:
        raise SystemExit(f"See {args.output} for unexpected results")


if __name__ == "__main__":
    main()
