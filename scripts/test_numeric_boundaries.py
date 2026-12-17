"""Check unit-bearing numbers with Decimal, including old CSV index reuse."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import tempfile
from unicodedata import normalize

from test_index_rowrule_migration import index, CURRENT


def amount(text):
    # Independent oracle for this corpus only. Do not NFKC arbitrary units.
    return Decimal(normalize("NFKC", text.strip("￥元")).replace("−", "-"))


def cases():
    for kind in ["number", "integer"]:
        values = ["−９５元", "95", "-95", "﹣９５元", "＋９５元", "﹢９５元", "－９５元", "96"]
        if kind == "number":
            values += ["￥．５元", "−．５元", "５E−１", "−5e﹣1", "0.5", "5"]
        numbers = list(map(amount, values))
        field = dict(name="v", type=kind, bareNumber=False)
        seen = set()
        duplicates = []
        for i, n in enumerate(numbers, 1):
            if n in seen:
                duplicates.append(("primary-key-duplicate", i))
            seen.add(n)
        yield kind + "-keys", [(dict(fields=[field], primaryKey="v"), values)], duplicates
        for rule, limit in [("minimum", 0), ("maximum", "－９５元"), ("enum", ["−９５元"])]:
            def valid(n):
                if rule == "minimum":
                    return n >= limit
                if rule == "maximum":
                    return n <= amount(limit)
                return n in set(map(amount, limit))
            target = dict(fields=[dict(field, constraints={rule: limit})])
            yield kind + "-" + rule, [(target, values)], [
                (rule, i) for i, n in enumerate(numbers, 1) if not valid(n)]
        for parent in ["95", "-95"]:
            key = dict(fields=[dict(name="v", type=kind)], primaryKey="v")
            link = dict(fields=[field], foreignKeys=[dict(fields="v", reference=dict(resource="parent", fields="v"))])
            yield kind + "-parent-" + parent, [(key, [parent]), (link, values)], [
                ("foreign-key", i) for i, n in enumerate(numbers, 1) if n != Decimal(parent)]
        plain = dict(name="v", type=kind)
        mixed = ["９５", "٩5", "𝟡5", "-９５", "０９５", "९६"]
        parent = dict(fields=[plain], primaryKey="v")
        child = dict(fields=[plain], foreignKeys=[dict(fields="v", reference=dict(resource="parent", fields="v"))])
        yield kind + "-bare-parent", [(parent, ["95"]), (child, mixed)], [
            ("foreign-key", i) for i, v in enumerate(mixed, 1) if Decimal(v) != Decimal(95)]
        invalid = ["²", "Ⅳ", "⑤", "5元", "9９a", "９．５", "−９５", "９５%"]
        yield kind + "-bare-not-digits", [(dict(fields=[plain]), invalid)], [
            ("type", i) for i in range(1, len(invalid) + 1)]
    yield "special", [(dict(fields=[dict(name="v", type="number", bareNumber=False)]),
                       ["NaN", "inf", "-INF", "-Inf"])], []
    for kind in ["number", "integer"]:
        column = dict(name="v", type=kind, bareNumber=False, constraints={"enum": [95, -95, 1]})
        yield kind + "-ordinary", [(dict(fields=[column], primaryKey="v"),
                                    ["USD 95", "-95元", "１"])], []
        yield kind + "-units", [(dict(fields=[dict(column, constraints={"enum":[95]})]),
                                  ["Rs．95", "Rs.95", "95-kg", "95EUR"])], []
    yield "symbol-fraction", [(dict(fields=[dict(name="v", type="number", bareNumber=False,
                                                  constraints={"enum":[0.95]})]),
                               ["$．95", "$.95", ".95"])], []
    malformed = [",,15", "15,,", "1.5,", "1.5,,元", "1.5e-", "1.5e+元", "1.5e−元", "15−", "1.5E", "1.5E ", "1.5E ", "1.5e-kg", "15−kg", "95 −", "95　－", "15 +", "1.5e 元"]
    numeric = dict(type="number", name="v", bareNumber=False)
    schema = dict(fields=[dict(numeric, groupChar=",")])
    yield "malformed", [(schema, malformed + ["1,234.5元", "95EUR", "Rs. 95", "95 kr."])], [
        ("type", i) for i in range(1, len(malformed) + 1)]
    yield "decimal-comma", [(dict(fields=[dict(numeric, decimalChar=",")]),
                             [".5", "0.5", "．５", "−,５元", "Rs.95"])], [("type", i) for i in (1, 2, 3)]


def package(folder, tables, inline):
    resources = []
    for name, (schema, values) in zip(["parent", "child"], tables):
        item = dict(name=name, schema=schema)
        if inline:
            item["data"] = [dict(v=x) for x in values]
        else:
            item["path"] = name + ".csv"
            with (folder / item["path"]).open("w", newline="", encoding="utf8") as out:
                csv.writer(out).writerows([["v"]] + [[x] for x in values])
        resources.append(item)
    manifest = folder / "datapackage.json"
    manifest.write_text(json.dumps(dict(resources=resources), ensure_ascii=False), encoding="utf8")
    return manifest


def run(cli, path, mode):
    args = ["validate-external", path, "--memory-mib", "1"] if mode == "disk" else ["validate", path]
    proc = subprocess.run(["node", cli, *args], capture_output=True, encoding="utf8")
    report = json.loads(proc.stdout)
    assert proc.returncode == int(not report["ok"]), (proc.stderr, report)
    if mode == "disk" and report.get("complete"):
        assert report["error_count"] == len(report["errors"])
    return report


def exercise(cli, folder):
    failures, checks = {}, 0
    for label, tables, expected in cases():
        for mode in ["csv", "disk", "inline"]:
            result = run(cli, package(folder, tables, mode == "inline"), mode)
            target = "child" if len(tables) == 2 else "parent"
            errors = result["errors"]
            actual = [(e["code"], e["row"]) for e in errors]
            for e in errors:
                assert e["resource"] == target, e
                if mode != "inline":
                    assert e["source"]["startLine"] == e["source"]["endLine"] == e["row"] + 1, e
            if sorted(actual) != sorted(expected) or result["ok"] != (not expected) or result.get("complete") is False:
                failures[label + "/" + mode] = dict(expected=expected, actual=actual)
            checks += 1
    # Keep the spelling of each JSON number on its way to the library.
    for field, raw in [("bytes", "4.00000000000000000001"), ("minLength", "-1e-5000"),
                       ("maxLength", "1.0000000000000000001")]:
        value = Decimal(raw)
        assert value < 0 or value != value.to_integral_value()
        (folder / "a.csv").write_bytes(b"v\nx\n")
        col = dict(name="v", type="string")
        item = dict(name="a", path="a.csv", schema=dict(fields=[col]))
        if field == "bytes":
            item[field] = "NUM"
        else:
            col["constraints"] = {field: "NUM"}
        path = folder / "datapackage.json"
        path.write_text(json.dumps(dict(resources=[item])).replace('"NUM"', raw), encoding="utf8")
        for mode in ["csv", "disk"]:
            result = run(cli, path, mode)
            if [e["code"] for e in result["errors"]] != ["descriptor"]:
                failures[field + "/" + mode] = result
            checks += 1
    return dict(checks=checks, mismatches=len(failures), failures=failures)


def reference(folder):
    # Deliberately record reference disagreements. The Python tool strips
    # minus-like prefixes. Decimal remains the sign oracle for this corpus.
    from frictionless import Package
    from importlib.metadata import version
    values = ["−９５元", "－９５元", "￥．５元", "５e−１", "-95", "95", "９５元"]
    field = dict(name="v", type="number", bareNumber=False)
    path = package(folder, [(dict(fields=[field]), values)], False)
    rows = Package(str(path)).get_resource("parent").read_rows()
    assert len(rows) == len(values)
    return dict(version=version("frictionless"), observations=[
        dict(input=x, decimal=str(amount(x)), frictionless=str(row["v"]))
        for x, row in zip(values, rows)])


def upgrade(old, folder):
    for changed in [True, False]:
        key = dict(name="v", type="integer", bareNumber=not changed)
        parent = dict(fields=[key], primaryKey="v")
        child = dict(fields=[dict(name="v", type="integer")],
                     foreignKeys=[dict(fields="v", reference=dict(resource="parent", fields="v"))])
        manifest = package(folder, [(parent, ["−９５元" if changed else "95"]), (child, ["95"])], False)
        db = folder / (str(changed) + ".sqlite")
        assert index(old, "build", manifest, db, "parent", "v")["revision"] == 1
        assert index(old, "validate", manifest, db)["ok"]
        assert index(CURRENT, "verify", db)["ok"]
        for command in ["validate", "update"]:
            output = index(CURRENT, command, manifest, db, code=2 if changed else 0)
            if changed:
                assert "build a new index" in output["error"], output
            else:
                assert output["ok"], output
    fresh = folder / "rebuilt.sqlite"
    manifest = package(folder, [(dict(fields=[dict(name="v", type="integer", bareNumber=False)],
                                      primaryKey="v"), ["−９５元"]), (child, ["95", "-95"])], False)
    assert index(CURRENT, "build", manifest, fresh, "parent", "v")["ok"]
    errors = index(CURRENT, "validate", manifest, fresh, "--verify-keys", code=1)["errors"]
    assert [(e["code"], e["row"]) for e in errors] == [("foreign-key", 1)], errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", action="store_true")
    parser.add_argument("--baseline-cli", type=Path, help="Built v0.43.0 CLI, for migration and A/B")
    if not __debug__:
        parser.error("Python assertions must be enabled")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        report = {"current": exercise(CURRENT, folder)}
        if args.reference:
            report["reference"] = reference(folder)
        if args.baseline_cli:
            report["baseline"] = exercise(args.baseline_cli.resolve(), folder)
            upgrade(args.baseline_cli.resolve(), folder)
            report["upgrade"] = "affected refused, unaffected reused, rebuilt key matched -95 only"
        print(json.dumps(report, indent=2))
        assert report["current"]["mismatches"] == 0
