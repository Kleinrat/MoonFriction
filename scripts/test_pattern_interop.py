"""Compare packaged CSV constraints with Frictionless 5.21.0 on Python 3.12.

Build the release JS API and install scripts/requirements-reference.txt first.
python scripts/test_pattern_interop.py --binary ./moonfriction --output patterns.json

Each pattern gets its own descriptor, with one data row per witness. The first
61 cells retain the t0..t60 order of the 0.45.6 review. No downloaded fixtures,
XML validator, or MoonFriction parser is used to produce the expectations.
"""
import argparse
import csv
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re
import subprocess
import tempfile

import frictionless


CLI = Path(__file__).resolve().with_name("cli.mjs")
MODES = {
    "default": [],
    "strict": ["--strict"],
    "xsd": ["--pattern-mode", "xsd"],
    "python": ["--pattern-mode", "python"],
    "reference": ["--reference-frictionless"],
}

# 1 = match, 0 = row error, E = descriptor rejection (no row read).
# XSD policy follows https://www.w3.org/TR/xmlschema-2/#regexs Appendix F:
# [1-9] repetition, [11-22] sets, ranges and subtraction, [24] escapes,
# F.1.1 Unicode categories and [37] multi-character escapes. \w excludes
# punctuation, separators and Other. \s includes only space, HT, LF and CR.
# Unescaped } and ambiguous hyphens pin the project's conservative syntax
# policy, not a consensus of XSD editions or libxml2 releases. Block names
# use the spelling in XSD 1.0 Appendix F, Table of Unicode Blocks (e.g. BasicLatin).
# The fourth column is ONLY for rules that raise re.error in Frictionless.
# XML extensions remain available in the importer; they are not agreements.
CASES = [
    (r"\^P\$", ["^P$", "^P"], "E", None),
    (r"[\$]", ["$", "x"], "E", None),
    (r"\$", ["$"], "E", None),
    ("a{1,2}{2}", ["a", "aa"], "E", "E"),
    ("a{3,2}", ["a", "aa"], "E", "E"),
    ("a}", ["a", "a}"], "E", None),
    ("[a-z-b]", ["a", "-", "b"], "E", None),
    ("[a-b-c]", ["a", "-", "c"], "E", None),
    ("[--z]", ["a", "-", "z"], "E", None),
    ("[^a-[b]]", ["a", "b", "c"], "001", "001"),
    ("[a-z-[a-[a]]]", ["a", "b", "c"], "111", "111"),
    (r"\p{IsBASIC-LATIN}", ["a", "🙂"], "E", "10"),
    (r"\w", ["_", "a", "Ω", "😀"], "0111", None),
    (r"\s", [" ", "\t", "\n", "\u2000"], "1110", None),
    ("^AB$", ["AB", "^AB$"], "01", None),
    ("AB", ["AB", "AB1"], "10", None),
    (r"\w+", ["A_01", "A😀", "A01"], "011", None),
    (r"\s+", ["\u2000", " ", "\xa0"], "010", None),
    (r"\$[0-9]+", ["$12", "12"], "E", None),
    ("[$][0-9]+", ["$12", "12"], "10", None),
    ("[A-Za-z0-9_]+", ["A_01", "A😀", "A01"], "101", None),
    (r"a\}", ["a}", "a"], "10", None),
    (r"\p{IsBasicLatin}", ["a", "🙂"], "10", "10"),
    (r"[a-z\-]", ["a", "-"], "11", None),
    (r"\p{L}+", ["中文", "Ab9"], "10", "10"),
    # Complements, bracket context, combining marks and commercial formats.
    (r"\W", ["_", "中", "😀", "\u0301", "⑴"], "10000", None),
    (r"\S", [" ", "\t", "\u2000", "\xa0", "Ω"], "00111", None),
    (r"\D", ["5", "９", "٤", "Ⅴ", "_"], "00011", None),
    (r"[^\w]+", ["_", "Ω", "😀", "€", "，"], "10001", None),
    (r"[\W\s]+", ["_", "A", "😀", "\u3000", "\t"], "10011", None),
    (r"^\$[0-9]+\.[0-9]{2}$", ["$0.05", "$2.0", "12.30", "$12.30x"], "E", None),
    (r"^[A-Z]{2}-\d{3}$", ["AB-023", "AB-１２３", "aB-023", "AB_023"], "0000", None),
    (r"[A-Z0-9_-]+", ["T-7", "A_B", "X–1"], "110", None),
    (r"\P{L}+", ["中", "🙂", "_"], "011", "011"),
    (r"\p{IsUnknownExample}", ["A", "7"], "E", "E"),
]


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def descriptor(root, field):
    schema = dict(fields=[dict(name="x", **field)], missingValues=[])
    package = dict(resources=[dict(name="sales", path="sales.csv", schema=schema)])
    path = root / "datapackage.json"
    path.write_text(json.dumps(package), encoding="utf8")
    return path


def observe(path, size, fallback):
    try:
        result = frictionless.validate(str(path))
    except re.error as error:
        require(fallback is not None, (path, error))
        return None, str(error)
    require(fallback is None, ("expected regex exception", path, result))
    require(not result.errors and len(result.tasks) == 1, result)
    task = result.tasks[0]
    require(task.stats["rows"] == size, task.stats)
    verdict = ["1"] * size
    for error in task.errors:
        require(error.type == "constraint-error" and '"pattern"' in error.note, error)
        row = error.row_number - 2
        require(0 <= row < size and verdict[row] == "1", error)
        verdict[row] = "0"
    require(result.valid == ("0" not in verdict), result)
    return "".join(verdict), None


def invoke(command, flags, size, report, *, csv_stop=False):
    proc = subprocess.run(command + flags, capture_output=True, timeout=30)
    report["runs"] += 1
    require(proc.returncode in (0, 1, 2), (command, flags, proc.stderr[:500]))
    data = json.loads(proc.stdout or proc.stderr)
    errors = data["errors"]
    require(data["ok"] is (not errors), data)
    if csv_stop:
        expected_exit = 1 if command[0] == "node" else 2
        require(proc.returncode == expected_exit and data["complete"] is False, data)
        return data
    require(proc.returncode == int(bool(errors)), (command, flags, data))
    if not errors or errors[0]["code"] != "descriptor":
        require(data.get("complete", True), data)
    require(data.get("error_count", len(errors)) == len(errors), data)
    if not errors:
        require(data["resources"] == [dict(name="sales", rows=size)], data)
    return data


def classify(data, size):
    errors = data["errors"]
    if len(errors) == 1 and errors[0]["code"] == "descriptor" and errors[0]["row"] == 0:
        return "E"
    verdict = ["1"] * size
    for item in errors:
        i = item["row"] - 1
        require(item["code"] == "pattern" and item["resource"] == "sales"
                and item["field"] == "x" and 0 <= i < size and verdict[i] == "1", item)
        verdict[i] = "0"
    return "".join(verdict)


def replay(root, commands, report):
    # Also exercise both disk-backed paths on representative rules.
    external_patterns = {CASES[i][0] for i in (0, 5, 10, 12, 13, 18, 25, 30)}
    for pattern, values, xsd, fallback in CASES:
        path = descriptor(root, dict(type="string", constraints=dict(pattern=pattern)))
        with (root / "sales.csv").open("w", encoding="utf8", newline="") as fp:
            csv.writer(fp, quoting=csv.QUOTE_ALL).writerows([["x"]] + [[v] for v in values])
        oracle, error = observe(path, len(values), fallback)
        expected = dict(default=xsd, strict=xsd, xsd=xsd, python=oracle or fallback, reference=oracle or fallback)
        differing = []
        if xsd != "E" and expected["python"] != "E":
            differing = [i for i, (a, b) in enumerate(zip(xsd, expected["python"], strict=True), 1) if a != b]
        actual = {}
        for policy, flags in MODES.items():
            for host, command in commands.items():
                if "external" in host and pattern not in external_patterns:
                    continue
                result = invoke(command, flags, len(values), report)
                verdict = classify(result, len(values))
                warnings = [(e["code"], e["resource"], e["field"], e["row"])
                            for e in result.get("warnings", [])]
                diagnostic_rows = differing if policy == "default" else []
                notices = [("pattern-dialect", "sales", "x", row) for row in diagnostic_rows]
                hint = policy == "default" and xsd == "E" and expected["python"] != "E"
                has_hint = any("--pattern-mode python" in e["message"] for e in result["errors"])
                if (verdict != expected[policy] or warnings != notices or (hint and not has_hint)
                        or result.get("warning_count", 0) != len(notices)):
                    report["mismatches"].append(dict(pattern=pattern, host=host, policy=policy,
                                                      expected=expected[policy], actual=verdict,
                                                      expected_warnings=notices, expected_hint=hint, result=result))
                if host == "native":
                    actual[policy] = verdict
        for i, value in enumerate(values):
            def cell(bits):
                return "descriptor" if bits == "E" else ("ok" if bits[i] == "1" else "pattern")

            row = dict(id="t" + str(len(report["cases"])), pattern=pattern, value=value,
                       frictionless=cell(oracle) if oracle else "error", exception=error,
                       group="no-verdict" if error else "comparable", xsd_expected=cell(xsd),
                       expected_warning=i + 1 in differing)
            row.update({mode: cell(bits) for mode, bits in actual.items()})
            report["cases"].append(row)


def isolation(root, commands, report):
    # A pattern-only switch must preserve the ordinary year and CSV policies.
    for kind, raw, normal, reference in [
        ("year", "10000", "ok", "type"),
        ("string", '"ab"x', "csv", "ok"),
    ]:
        descriptor(root, dict(type=kind))
        (root / "sales.csv").write_bytes(f"x\r\n{raw}\r\n".encode())
        for policy, flags in MODES.items():
            target = reference if policy == "reference" else normal
            for host, command in commands.items():
                stop = target == "csv" and host.endswith("-external")
                result = invoke(command, flags, 1, report, csv_stop=stop)
                codes = [e["code"] for e in result["errors"]]
                expected = [] if target == "ok" else [target]
                notices = [e["code"] for e in result.get("warnings", [])]
                repair = kind == "string" and policy == "reference"
                if codes != expected or ("csv-trailing-text" in notices) != repair:
                    report["mismatches"].append(dict(control=kind, host=host, policy=policy,
                                                      expected=expected, result=result))
                report["controls"].append(dict(kind=kind, policy=policy, host=host,
                                                errors=codes, warnings=notices))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cli", type=Path, default=CLI)
    args = parser.parse_args()
    require(version("frictionless") == "5.21.0", version("frictionless"))
    binary = args.binary.resolve()
    require(sum(len(c[1]) for c in CASES[:14]) == 36 and sum(len(c[1]) for c in CASES[:25]) == 61,
            "review case IDs changed")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "datapackage.json"
        commands = {
            "native": [binary, "validate", path],
            "node": ["node", args.cli.resolve(), "validate", path],
            "native-external": [binary, "validate", path, "--external", "--memory-mib", "1"],
            "node-external": ["node", args.cli.resolve(), "validate-external", path, "--memory-mib", "1"],
        }
        report = dict(frictionless=version("frictionless"), python=platform.python_version(),
                      system=platform.platform(), node=subprocess.check_output(["node", "-v"]).decode().strip(),
                      binary_sha256=sha256(binary.read_bytes()).hexdigest(), hosts=list(commands),
                      policies=MODES, runs=0, cases=[], controls=[], mismatches=[])
        replay(root, commands, report)
        isolation(root, commands, report)
    cases = report["cases"]
    comparable = [r for r in cases if r["frictionless"] != "error"]
    summary = dict(patterns=len(CASES), cases=len(cases), legacy=61,
                   compared=len(comparable), reference_errors=len(cases) - len(comparable),
                   warning_cells=sum(r["expected_warning"] for r in cases),
                   controls=len(report["controls"]), runs=report["runs"], mismatches=len(report["mismatches"]))
    for policy in MODES:
        summary[policy + "_differences"] = sum(r[policy] != r["frictionless"] for r in comparable)
    report["summary"] = summary
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(summary))
    if report["mismatches"]:
        raise SystemExit(f"See {args.output} for unexpected results")


if __name__ == "__main__":
    main()
