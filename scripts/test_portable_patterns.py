"""Exercise Node pattern exports via the two CLIs and real Frictionless 5.21.0.

Build release JS and install scripts/requirements-reference.txt in Python 3.12.
python scripts/test_portable_patterns.py --binary ./moonfriction --output results.json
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


# 0.45.7's 21 Python re exceptions, each in a separate source package.
# XSD Appendix F: invalid repetitions and unknown blocks fail at schema time.
# [^a-[b]] excludes both a and b, and [a-[a]] denotes the empty set.
# The alias verdict applies only after explicit consent to use IsBasicLatin.
ALIAS = r"\p{IsBASIC-LATIN}"
NESTED = "[a-z-[a-[a]]]"
BLOCK = r"\p{IsBasicLatin}"
REVIEW = [
    ("t5", "a{1,2}{2}", "a", "descriptor"),
    ("t6", "a{1,2}{2}", "aa", "descriptor"),
    ("t7", "a{3,2}", "a", "descriptor"),
    ("t8", "a{3,2}", "aa", "descriptor"),
    ("t20", "[^a-[b]]", "a", "pattern"),
    ("t21", "[^a-[b]]", "b", "pattern"),
    ("t22", "[^a-[b]]", "c", "ok"),
    ("t23", NESTED, "a", "ok"),
    ("t24", NESTED, "b", "ok"),
    ("t25", NESTED, "c", "ok"),
    ("t26", ALIAS, "a", "ok"),
    ("t27", ALIAS, "🙂", "pattern"),
    ("t55", BLOCK, "a", "ok"),
    ("t56", BLOCK, "🙂", "pattern"),
    ("t59", r"\p{L}+", "中文", "ok"),
    ("t60", r"\p{L}+", "Ab9", "pattern"),
    ("t97", r"\P{L}+", "中", "pattern"),
    ("t98", r"\P{L}+", "🙂", "ok"),
    ("t99", r"\P{L}+", "_", "ok"),
    ("t100", r"\p{IsUnknownExample}", "A", "descriptor"),
    ("t101", r"\p{IsUnknownExample}", "7", "descriptor"),
]
MODES = {"xsd": "--portable-patterns", "python": "--python-patterns"}
FIELDS = {
    "letters": r"\p{L}+", "nested": NESTED, "amount": r"[$][0-9]+\.[0-9]{2}",
    "branch": "AB|CD", "nonletter": r"\P{L}+", "block": BLOCK, "exclude": "[^a-[b]]",
}
# U+1C89 became a letter in Unicode 16. A Python 3.12 category shortcut
# would lose it. U+10400 exercises a supplementary-plane letter.
GOOD = [
    ["中文", "a", "$12.34", "AB", "🙂", "a", "c"],
    ["\U00010400\u1c89", "z", "$0.01", "CD", "_", "Z", "🙂"],
]
# Change one cell in a fresh row after successful export. Include counterparts
# of every rejected data value from the review, including normalized t27.
CHANGES = [
    ("letters", "中文\n"), ("nested", "a\n"),
    ("letters", "中文\r\n"), ("nested", "a\r\n"),
    ("letters", "Ab9"), ("nested", "A"), ("amount", "$1.2"),
    ("amount", "12.34"), ("branch", "AB1"), ("branch", "XCD"),
    ("nonletter", "中"), ("block", "🙂"), ("exclude", "a"), ("exclude", "b"),
]


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def write_csv(path, fields, rows):
    with path.with_name("sales.csv").open("w", encoding="utf-8", newline="") as stream:
        csv.writer(stream, quoting=csv.QUOTE_ALL).writerows([list(fields), *rows])


def package(root, fields, rows):
    root.mkdir()
    path = root / "datapackage.json"
    schema = dict(fields=[dict(name=name, type="string", constraints=dict(pattern=rule, required=True))
                          for name, rule in fields.items()], missingValues=[])
    data = dict(resources=[dict(name="sales", path="sales.csv", schema=schema)])
    path.write_text(json.dumps(data), encoding="utf-8")
    write_csv(path, fields, rows)
    return path


def invoke(command, expected, rows=1, field="x"):
    proc = subprocess.run(command, capture_output=True, timeout=30)
    check(proc.returncode == int(expected != "ok"),
          (command, expected, proc.returncode, proc.stdout[:500], proc.stderr[:500]))
    report = json.loads(proc.stdout)
    check(report["ok"] is (expected == "ok"), (command, report))
    errors = [(e["code"], e["resource"], e["field"], e["row"]) for e in report["errors"]]
    target = [] if expected == "ok" else [(expected, "sales", field, 0 if expected == "descriptor" else rows)]
    check(errors == target, (command, target, report))
    if expected == "ok":
        check(report["resources"] == [dict(name="sales", rows=rows)], report)
    return report


def reference(path, rows, field=None):
    result = frictionless.validate(str(path))
    check(not result.errors and len(result.tasks) == 1, result)
    task = result.tasks[0]
    check(task.stats["rows"] == rows, task.stats)
    if result.valid:
        check(not task.errors, task.errors)
        return "ok"
    check(field and len(task.errors) == 1, task.errors)
    error = task.errors[0]
    check(error.type == "constraint-error" and '"pattern"' in error.note
          and error.field_name == field and error.row_number == rows + 1, error)
    return "pattern"


def reread(commands, path, mode, rows, field=None):
    expected = "pattern" if field else "ok"
    for command in commands:
        invoke([*command, "validate", path, "--pattern-mode", mode], expected, rows, field)
    return reference(path, rows, field)


def snapshot(root):
    return {p.name: p.read_bytes() for p in root.iterdir()}


def export(node, path, dest, mode, expected, *, normalize=False, rows=1, field="x"):
    before = snapshot(path.parent)
    flags = [MODES[mode]] if mode else []
    if normalize:
        flags.append("--normalize-pattern-blocks")
    report = invoke([*node, "export", path, dest, *flags], expected, rows, field)
    check(before == snapshot(path.parent), ("changed source", path))
    if expected != "ok":
        check(not dest.exists(), ("wrote rejected package", dest))
        return
    out = dest / path.name
    check((dest / "sales.csv").read_bytes() == before["sales.csv"], dest)
    data = json.loads(out.read_bytes())
    if mode:
        original = json.loads(before[path.name])
        fields = data["resources"][0]["schema"]["fields"]
        for item, old in zip(fields, original["resources"][0]["schema"]["fields"], strict=True):
            rule = item["constraints"]["pattern"]
            check(not any(token in rule for token in (r"\p{", r"\P{", "-[")), (dest, rule))
            check(rule.endswith(r"\Z") == (mode == "python"), (dest, rule))
            re.compile(rule)
            item["constraints"]["pattern"] = old["constraints"]["pattern"]
        check(data == original, ("changed unrelated metadata", dest))
    else:
        check(data == json.loads(before[path.name]), ("changed default export", dest))
        hint = report.get("patternExportHint", "")
        check("--python-patterns" in hint, report)
    return out


def review(root, commands, cases):
    for name, rule, value, expected in REVIEW:
        source = package(root / name, {"x": rule}, [[value]])
        try:
            reference(source, 1)
        except re.error as exc:
            original = str(exc)
        else:
            raise AssertionError((name, "expected original Python regex exception"))
        row = dict(id=name, pattern=rule, value=value, original_re_error=original, normalized=rule == ALIAS)
        for mode in MODES:
            dest = root / f"{name}-{mode}"
            if rule == ALIAS:
                export(commands[0], source, dest, mode, "descriptor")
            elif rule == r"\p{IsUnknownExample}":
                export(commands[0], source, dest, mode, "descriptor", normalize=True)
            out = export(commands[0], source, dest, mode, expected, normalize=rule == ALIAS)
            if out:
                check(reread(commands, out, mode, 1) == "ok", name)
            row[mode] = expected
        cases.append(row)


def controls(root, commands, cases):
    node = commands[0]
    source = package(root / "mixed", FIELDS, GOOD)
    export(node, source, root / "default", None, "ok", rows=len(GOOD))
    # A matching pattern cannot override an unrelated source constraint.
    limited = package(root / "limited", {"x": r"\p{L}+"}, [["ABC"]])
    data = json.loads(limited.read_bytes())
    data["resources"][0]["schema"]["fields"][0]["constraints"]["maxLength"] = 2
    limited.write_text(json.dumps(data), encoding="utf-8")
    for mode, flag in MODES.items():
        export(node, limited, root / f"{mode}-limited", mode, "maxLength")
        before = snapshot(source.parent)
        proc = subprocess.run([*node, "export", source, source.parent, flag], capture_output=True, timeout=30)
        check(proc.returncode == 2 and snapshot(source.parent) == before, ("in-place export", mode))
        out = export(node, source, root / mode, mode, "ok", rows=len(GOOD))
        check(reread(commands, out, mode, len(GOOD)) == "ok", mode)
        fields = json.loads(out.read_bytes())["resources"][0]["schema"]["fields"]
        rules = {item["name"]: re.compile(item["constraints"]["pattern"]) for item in fields}
        for i, (field, value) in enumerate(CHANGES):
            check(rules[field].fullmatch(value) is None, (mode, field, value))
            if mode == "python":
                check(rules[field].match(value) is None, (field, value))
            bad = GOOD[0].copy()
            bad[list(FIELDS).index(field)] = value
            rows = [*GOOD, bad]
            write_csv(out, FIELDS, rows)
            actual = reread(commands, out, mode, len(rows), field)
            # Frictionless wraps the XSD copy in ^...$. A final LF and a
            # top-level alternative can therefore escape whole-cell checking.
            if mode == "xsd" and value in ("中文\n", "a\n"):
                check(actual == "ok", (field, value, actual))
            else:
                check(actual == "pattern", (mode, field, value, actual))
            cases.append(dict(id=f"{mode}-change-{i}", field=field, value=value,
                              mode=mode, node="pattern", native="pattern", frictionless=actual))
            if value in ("中文\n", "a\n", "AB1"):
                # Bad original rows must stop export even if Python's
                # implicit anchors would otherwise hide the mismatch.
                edited = package(root / f"{mode}-input-{i}", FIELDS, rows)
                export(node, edited, root / f"{mode}-bad-{i}", mode, "pattern", rows=len(rows), field=field)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cli", type=Path, default=Path(__file__).with_name("cli.mjs"))
    args = parser.parse_args()
    check(version("frictionless") == "5.21.0", version("frictionless"))
    commands = [["node", args.cli.resolve()], [args.binary.resolve()]]
    cases = []
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        review(root, commands, cases)
        controls(root, commands, cases)
    check([r["id"] for r in cases if r.get("frictionless") == "ok"] == ["xsd-change-0", "xsd-change-1"], cases)
    counts = {v: sum(r.get("python") == v for r in cases) for v in ("ok", "pattern", "descriptor")}
    check(counts == dict(ok=9, pattern=6, descriptor=6), counts)
    summary = dict(review=len(REVIEW), alias_opt_in=sum(r.get("normalized", False) for r in cases),
                   review_per_mode=counts, in_place_rejected=True, max_length_preserved=True,
                   mutations_per_mode=len(CHANGES), fields=len(FIELDS), default_hint=True,
                   xsd_frictionless_accepted_changes=[r["id"] for r in cases if r.get("frictionless") == "ok"],
                   python=platform.python_version(), frictionless=version("frictionless"), system=platform.platform(),
                   node=subprocess.check_output(["node", "-v"]).decode().strip(),
                   binary_sha256=sha256(args.binary.read_bytes()).hexdigest())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(dict(summary=summary, cases=cases), ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
