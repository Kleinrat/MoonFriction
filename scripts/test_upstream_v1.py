"""Replay pinned Frictionless field tests through typed MoonBit cells and CSV validation."""

import argparse
import ast
from collections import Counter
import csv
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from dateutil import tz
import frictionless
import isodate

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "c08fa29cb0708427ae65bb689ded8e2691078a82"
# Git blob IDs of frictionless/fields/__spec__/test_<type>.py at that commit.
BLOBS = {
    "any": "190e4b6f53582c92a173a0fb46b57a756af1ef00",
    "array": "ac26d5ce8cbc6e60cea14d7289ab9a624c5853b6",
    "boolean": "574bf81c2c6f62e2ec78ed92d2147eb2083da603",
    "date": "c4dd568565e14458cbdfd19cb51124af69bcb0a7",
    "datetime": "b6f2c98b299e00705f83862a63f2cd6fd7812ca0",
    "duration": "bfd588f5183baacd9f49ba9f65cc058c5a57d910",
    "geojson": "51e5a31ea68831f1861858e0493ee4232263a652",
    "geopoint": "af6e53ee8cbbe56fa3be98283c87efd0ab40ed68",
    "integer": "7e3431d40d0b3a75a1095012b98883fd96b9c7e9",
    "list": "a1c002e889ecf4f0ba8006930f2b7569db230dda",
    "number": "d103adf52adba49585988eb9874136772abb4cb5",
    "object": "cbe2364da093172722fcd7b8da406024805fc583",
    "string": "24a83794f4e066b1059d91f3b030d6fd7ceb767e",
    "time": "3e6f7f70c288d179633dad559c5704ca3c7f6876",
    "year": "059e41a0a6c6ef6686afb048bf74f0a09debb348",
    "yearmonth": "a051583d42b02392bd1f00a1421c1a4bfc2bddb1",
}


def check(condition, context):
    if not condition:
        raise AssertionError(context)


def target_value(node):
    # Decode only constructors used by the pinned expected values. Do not import
    # upstream test modules or execute Python source extracted from decorators.
    if isinstance(node, ast.Call):
        constructors = {
            "Decimal": Decimal, "date": date, "datetime": datetime, "time": time,
            "tz.tzutc": tz.tzutc, "tz.tzoffset": tz.tzoffset,
            "datetime.timedelta": timedelta, "isodate.Duration": isodate.Duration,
        }
        create = constructors[ast.unparse(node.func)]
        return create(*(target_value(v) for v in node.args),
                      **{kw.arg: target_value(kw.value) for kw in node.keywords})
    return ast.literal_eval(node)


def cases_from_wheel():
    check(frictionless.__version__ == "5.21.0", frictionless.__version__)
    path = Path(frictionless.__file__).parent / "fields" / "__spec__"
    check({f.stem[5:] for f in path.glob("test_*.py")} == set(BLOBS), path)
    excluded = {}
    tests = []
    for kind, blob in BLOBS.items():
        data = (path / f"test_{kind}.py").read_bytes()
        digest = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        check(digest == blob, (kind, digest, blob))
        tree = ast.parse(data)
        func, = (f for f in tree.body if isinstance(f, ast.FunctionDef)
                 and f.name == f"test_{kind}_read_cell")
        decorator, = func.decorator_list
        check(ast.unparse(decorator.func) == "pytest.mark.parametrize", kind)
        names = [n.strip() for n in ast.literal_eval(decorator.args[0]).split(",")]
        for row in decorator.args[1].elts:
            uid = f"{kind}:{row.lineno}"
            check(len(names) == len(row.elts), uid)
            params = dict(zip(names, row.elts))
            source = params["source"]
            fmt = ast.literal_eval(params["format"]) if "format" in params else None
            if kind == "list":
                excluded[uid] = "list extension"
            elif not isinstance(source, ast.Constant) or not isinstance(source.value, str):
                excluded[uid] = "non-string input"
            elif fmt.startswith("fmt:") or fmt == "invalid":
                excluded[uid] = "deprecated format" if fmt.startswith("fmt:") else "invalid format"
            else:
                options = ast.literal_eval(params["options"]) if "options" in params else {}
                field = dict(name="value", type=kind, format=fmt, **options)
                expected = target_value(params["target"])
                actual, notes = frictionless.Field.from_descriptor(field).read_cell(source.value)
                check(actual == expected, (uid, actual, expected))
                rejected = expected is None and source.value != ""
                check(set(notes or {}) == ({"type"} if rejected else set()), (uid, notes))
                tests.append(dict(id=uid, field=field, raw=source.value,
                                  reference=logical(kind, actual, rejected)))
    return tests, excluded


def logical(kind, value, rejected):
    if rejected:
        return ["error", "type"]
    if value is None:
        return ["missing", ""]
    if kind == "boolean":
        return ["boolean", str(value).lower()]
    if kind in {"number", "integer"}:
        return [kind, str(Decimal(value).normalize())]
    if kind in {"string", "any"}:
        return ["text", value]
    if kind in {"geojson", "geopoint", "object", "array"}:
        return ["structured", list(map(float, value)) if kind == "geopoint" else value]
    if kind == "duration":
        span = getattr(value, "tdelta", value)
        months = int(getattr(value, "years", 0) * 12 + getattr(value, "months", 0))
        seconds = int(span.total_seconds())
        value = "P" + (f"{months}M" if months else "") + (f"T{seconds}S" if seconds else "")
    elif kind == "yearmonth":
        value = "%04d-%02d" % value
    elif kind == "year":
        value = str(value)
    else:
        if kind != "date" and value.tzinfo is not None:
            if kind == "time":
                value = datetime.combine(date(2000, 1, 1), value).astimezone(timezone.utc).timetz()
            else:
                value = value.astimezone(timezone.utc)
        value = value.isoformat().replace("+00:00", "Z")
    return ["temporal", value]


CONSUMER = r'''
fn inspect_cell(cell : @core.Cell) -> (String, String) {
  match cell {
    Missing => ("missing", "")
    TextValue(v) => ("text", v)
    IntegerValue(v) => ("integer", v.to_string())
    NumberValue(v) => ("number", v.to_string())
    BooleanValue(v) => ("boolean", v.to_string())
    StructuredValue(v) => ("structured", v)
    TemporalValue(v) => ("temporal", v)
    _ => abort("Unexpected cell kind in the fixed input set")
  }
}

fn main {
  let data = #|INPUT
  let cases : Array[(String, String)] = @json.from_json(@json.parse(data)) catch {
    _ => abort("Invalid case data")
  }
  for pair in cases {
    let schema = @core.parse_table_schema(pair.0).unwrap()
    let report = schema.validate("sample", ["value"], [[pair.1]])
    if report.valid() {
      println(@json.to_json(inspect_cell(report.table.rows[0][0])).stringify())
    } else {
      guard report.errors is [e] && e.row == 1 && e.field == "value" else {
        abort("Unexpected diagnostic")
      }
      println(@json.to_json(("error", e.code)).stringify())
    }
  }
}
'''


def read_cells(root, module, tests, target, strict):
    version = re.search(r'(?m)^version\s*=\s*"([^"]+)"', (module / "moon.mod").read_text())[1]
    app = root / "consumer"
    app.mkdir()
    (root / "moon.work").write_text("members = " + json.dumps(["consumer", module.as_posix()]) + "\n")
    (app / "moon.mod").write_text(
        f'name = "integration/fields"\nversion = "0.0.1"\nimport {{ "Kleinrat/frictionless@{version}" }}\n')
    (app / "moon.pkg").write_text(
        'import { "Kleinrat/frictionless/src/core", "moonbitlang/core/json" }\npkgtype(kind: "executable")\n')
    pairs = [(json.dumps(dict(fields=[t["field"]])), t["raw"]) for t in tests]
    consumer = CONSUMER
    # The original library entry point stays strict, including on older versions.
    if not strict:
        consumer = consumer.replace("@core.parse_table_schema", "@core.FieldPolicy::Frictionless5.parse_table_schema")
    (app / "main.mbt").write_text(consumer.replace("INPUT", json.dumps(pairs)), encoding="utf-8")
    result = subprocess.run(["moon", "run", ".", "--target", target], cwd=app, check=True,
                            stdout=subprocess.PIPE, encoding="utf-8", timeout=180)
    check(not (root / ".mooncakes/Kleinrat/frictionless").exists(), "Unexpected registry fallback")
    lines = result.stdout.splitlines()
    check(len(lines) == len(tests), (len(lines), len(tests)))
    for t, line in zip(tests, lines):
        tag, value = json.loads(line)
        if tag == "structured":
            value = json.loads(value)
        if tag in {"integer", "number"}:
            value = str(Decimal(value).normalize())
        t["moonbit"] = [tag, value]
    return version


def make_package(root, tests):
    groups = {}
    for test in tests:
        descriptor = json.dumps(test["field"], sort_keys=True)
        groups.setdefault(descriptor, []).append(test)
    resources = []
    for n, group in enumerate(groups.values()):
        name = f"cases-{n}"
        path = root / (name + ".csv")
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["uid", "value"])
            for row, test in enumerate(group, 1):
                test.update(resource=name, row=row)
                writer.writerow([test["id"], test["raw"]])
        fields = [dict(name="uid", type="string"), group[0]["field"]]
        resources.append(dict(name=name, path=path.name, encoding="utf-8", schema=dict(fields=fields)))
    manifest = root / "datapackage.json"
    manifest.write_text(json.dumps(dict(resources=resources)), encoding="utf-8")
    return manifest, {group[0]["resource"]: len(group) for group in groups.values()}


def diagnostics(tests, implementation):
    return sorted((t["resource"], t["row"], "value", t["row"] + 1, "type")
                  for t in tests if t[implementation][0] == "error")


def check_reference(path, tests, counts):
    report = frictionless.Package(str(path)).validate()
    check(not report.errors and len(report.tasks) == len(counts)
          and {task.name for task in report.tasks} == counts.keys(), report)
    actual = []
    for task in report.tasks:
        check(task.stats["rows"] == counts[task.name], task)
        for e in task.errors:
            check(e.type == "type-error", e)
            actual.append((task.name, e.row_number - 1, e.field_name, e.row_number, "type"))
    expected = diagnostics(tests, "reference")
    check(report.valid == (not expected) and sorted(actual) == expected, (actual, expected))


def check_cli(label, cmd, tests, counts, warning_codes):
    proc = subprocess.run(cmd, capture_output=True, timeout=90)
    check(proc.returncode in (0, 1), (cmd, proc.returncode, proc.stderr[:1000]))
    report = json.loads(proc.stdout)
    check("fieldPolicy" not in report and "policyNotice" not in report, (cmd, report))
    if warning_codes:
        warnings = report["warnings"]
        check(report["warning_count"] == len(warnings) == len(warning_codes), (cmd, warnings))
        expected_warnings = sorted((t["resource"], t["row"], warning_codes[t["id"]])
                                   for t in tests if t["id"] in warning_codes)
        for w in warnings:
            line = w["row"] + 1
            check(w["message"] and w["field"] == "value" and
                  w["source"] == dict(path=w["resource"] + ".csv", startLine=line, endLine=line), w)
        check(sorted((w["resource"], w["row"], w["code"]) for w in warnings) == expected_warnings,
              (label, warnings, expected_warnings))
    else:
        check("warning_count" not in report and "warnings" not in report, (cmd, report))
    expected = diagnostics(tests, "moonbit")
    check(proc.returncode == int(bool(expected)) and report["ok"] == (not expected), report)
    if label != "node":
        check(report["complete"] and report["error_count"] == len(expected), label)
    # In-memory validation reports row totals only for tables that passed.
    failed = {resource for resource, *_ in expected}
    expected_counts = {k: n for k, n in counts.items() if label.endswith("-external") or k not in failed}
    resources = report["resources"]
    check(len(resources) == len(expected_counts)
          and {r["name"]: r["rows"] for r in resources} == expected_counts, (label, resources))
    actual = []
    for error in report["errors"]:
        source = error["source"]
        check(source["path"] == error["resource"] + ".csv" and source["startLine"] == source["endLine"], error)
        actual.append((error["resource"], error["row"], error["field"], source["startLine"], error["code"]))
    check(sorted(actual) == expected, (actual, expected))


# A changed value, error category, or location is a regression even if the number
# of disagreements is unchanged. Each key refers to an immutable upstream row.
REJECTIONS = {
    "datetime:15": "default datetime needs an explicit zone",
    "geojson:33": "standalone arcs without a Topology root",
}
WARNINGS = {"datetime:15": "datetime-no-zone", "geojson:33": "topojson-fragment"}
OLD_REJECTIONS = {
    "datetime:28": "any datetime needs an explicit zone",
    "datetime:30": "English datetime without an explicit zone",
    "integer:21": "strict bare integer whitespace",
    "number:28": "strict bare number whitespace",
}
BEFORE = {
    "date:23": "ordinal day",
    "time:28": "AM/PM clock",
    "number:102": "non-bare trailing period",
}


def differences(tests, baseline):
    rejected = dict(REJECTIONS)
    old_temporal = baseline in ("0.45.0", "0.45.1")
    if old_temporal:
        rejected.update(OLD_REJECTIONS)
    if baseline == "0.45.0":
        rejected.update(BEFORE)
    changed = {}
    for test in tests:
        uid, ref, actual = test["id"], test["reference"], test["moonbit"]
        if uid in rejected:
            check(ref[0] not in {"error", "missing"} and actual == ["error", "type"], test)
            changed[uid] = rejected[uid]
        elif old_temporal and uid == "datetime:39":
            check(ref[0] == "temporal" and actual == ["temporal", ref[1] + "Z"], test)
            changed[uid] = "explicit format without zone gets a UTC key"
        else:
            check(actual == ref, test)
    check(set(changed) == set(rejected) | ({"datetime:39"} if old_temporal else set()), changed)
    return changed


def check_package(root, module, binary, tests, flags, warning_codes):
    root.mkdir()
    manifest, counts = make_package(root, tests)
    check_reference(manifest, tests, counts)
    cli = module / "scripts/cli.mjs"
    commands = {
        "node": ["node", cli, "validate", manifest],
        "node-external": ["node", cli, "validate-external", manifest, "--max-errors", "500"],
    }
    if binary:
        commands["native"] = [binary.resolve(), "validate", manifest, "--max-errors", "500"]
        commands["native-external"] = commands["native"] + ["--external"]
    for label, cmd in commands.items():
        check_cli(label, cmd + flags, tests, counts, warning_codes)
    return list(commands), len(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, default=ROOT, help="local built module and CLI")
    parser.add_argument("--target", default="js", choices=("js", "native", "wasm-gc"))
    parser.add_argument("--binary", type=Path, help="also check the standalone executable")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--strict", action="store_true", help="require both strict rejections")
    mode.add_argument("--compat-frictionless", action="store_true",
                      help="exercise the explicit alias for the default CLI behavior")
    for version in ("0.45.0", "0.45.1", "0.45.2"):
        mode.add_argument("--baseline-" + version.replace(".", ""), dest="baseline",
                          action="store_const", const=version,
                          help=f"require the original default behavior of {version}")
    parser.add_argument("--report", type=Path, help="write per-case evidence outside the source tree")
    args = parser.parse_args()
    tests, excluded = cases_from_wheel()
    check(len(tests) == 214 and len(excluded) == 129, (len(tests), len(excluded)))
    module = args.local.resolve()
    with tempfile.TemporaryDirectory(prefix="upstream-v1-") as folder:
        root = Path(folder)
        strict = args.strict or args.baseline is not None
        flags = ["--strict"] if args.strict else ["--compat-frictionless"] if args.compat_frictionless else []
        warning_codes = {} if strict else WARNINGS
        version = read_cells(root, module, tests, args.target, strict)
        check(not args.baseline or version == args.baseline, version)
        if strict:
            changed = differences(tests, args.baseline)
        else:
            # Compare the entire input set without the strict policy exception list.
            for test in tests:
                check(test["moonbit"] == test["reference"], test)
            changed = {}
        commands, resources = check_package(root / "full", module, args.binary, tests, flags, warning_codes)
        # A validator that only reports failures must also pass the clean subset.
        clean = [dict(t) for t in tests if t["reference"][0] != "error" and t["id"] not in changed]
        check_package(root / "clean", module, args.binary, clean, flags, warning_codes)
    summary = dict(frictionless=frictionless.__version__, upstream=COMMIT, moonfriction=version,
                   policy="strict" if strict else "frictionless5", cli_flags=flags, warnings=warning_codes,
                   target=args.target, cli=commands, resources=resources, clean=len(clean),
                   excluded=Counter(excluded.values()), included=len(tests), equal=len(tests) - len(changed),
                   reference=Counter(t["reference"][0] for t in tests),
                   moonbit=Counter(t["moonbit"][0] for t in tests), differences=changed)
    if args.report:
        report = dict(summary=summary, blobs=BLOBS, excluded=excluded, cases=tests,
                      license=(ROOT / "third_party/frictionless-LICENSE").read_text(encoding="utf-8"))
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
