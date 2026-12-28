"""Repair the warehouse and school examples using CLI diagnostics, then read the exports.
Run after sh scripts/build.sh with scripts/requirements-reference.txt installed.
"""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import frictionless

ROOT = Path(__file__).resolve().parents[1]


def cli(*args, status=0):
    process = subprocess.run(["node", ROOT / "scripts/cli.mjs", *args],
                             capture_output=True, encoding="utf-8")
    assert process.returncode == status, (args, process.stdout, process.stderr)
    result = json.loads(process.stdout)
    assert result["ok"] == (status == 0), result
    return result


def rejected(path, expected, deferred):
    # A failed field prevents dependent key checks until the next validation.
    # Frictionless reports both kinds at once and counts the header as row 1.
    errors = cli("validate", path, status=1)["errors"]
    actual = [(e["resource"], e["row"], e["field"], e["code"]) for e in errors]
    assert sorted(actual) == sorted(expected), actual
    report = frictionless.Package(str(path)).validate()
    assert not report.valid
    reference = []
    for task in report.to_dict()["tasks"]:
        for error in task["errors"]:
            field = error["fieldNames"][0] if error["type"] == "foreign-key" else error["fieldName"]
            reference.append((task["name"], error["rowNumber"] - 1, field, error["type"]))
    codes = {"foreign-key": "foreign-key", "type": "type-error",
             "required": "constraint-error", "minimum": "constraint-error"}
    assert sorted(reference) == sorted((r, n, f, codes[c]) for r, n, f, c in expected + deferred), reference
    print(path.parent.name, "rejected", actual, "Frictionless", reference)
    return errors


def read_back(path, counts):
    output = path.parent.with_name(path.parent.name + "-out")
    manifest = output / "datapackage.json"
    for command in [("validate", path), ("export", path, output), ("validate", manifest)]:
        report = cli(*command)
        assert report["resources"] == [{"name": name, "rows": n} for name, n in counts.items()], report
    package = frictionless.Package(str(manifest))
    assert package.validate().valid
    rows = {r.name: [dict(row) for row in r.read_rows()] for r in package.resources}
    print(path.parent.name, "repaired and imported", rows)
    return rows


def dispatch(folder):
    example = ROOT / "examples/standard-exchange"
    path = shutil.copytree(example, folder / example.name) / "multipart.json"
    descriptor = json.loads(path.read_text(encoding="utf-8"))
    data = descriptor["resources"][1]["data"]
    data[1][1], data[2][2] = "P99", 0
    key = ("shipments", 1, "sku", "foreign-key")
    quantity = ("shipments", 2, "quantity", "minimum")
    for expected, deferred, value in [([quantity], [key], 1), ([key], [], "P30")]:
        path.write_text(json.dumps(descriptor), encoding="utf-8")
        error, = rejected(path, expected, deferred)
        data[error["row"]][data[0].index(error["field"])] = value
    path.write_text(json.dumps(descriptor), encoding="utf-8")
    assert descriptor == json.loads((example / path.name).read_text(encoding="utf-8"))
    rows = read_back(path, {"products": 3, "shipments": 2})
    assert [r["sku"] for r in rows["products"]] == ["P10", "P20", "P30"]
    assert rows["shipments"] == [dict(zip(data[0], row)) for row in data[1:]]


def school(folder):
    example = ROOT / "examples/school"
    path = shutil.copytree(example, folder / example.name) / "datapackage.json"
    (path.parent / "students.csv").write_bytes(b"id,name,active\n1,Alice,true\n2,,false\n")
    (path.parent / "grades.csv").write_bytes(b"student_id,score\n1,N/A\n999,86\n")
    fields = [("students", 2, "name", "required"), ("grades", 1, "score", "type")]
    key = ("grades", 2, "student_id", "foreign-key")
    for expected, deferred in [(fields, [key]), ([key], [])]:
        for error in rejected(path, expected, deferred):
            source = error["source"]
            line = error["row"] + 1
            assert source == {"path": error["resource"] + ".csv", "startLine": line, "endLine": line}
            table = path.parent / source["path"]
            with table.open(encoding="utf-8", newline="") as stream:
                rows = list(csv.reader(stream))
            column = rows[0].index(error["field"])
            with (example / table.name).open(encoding="utf-8", newline="") as stream:
                rows[line - 1][column] = list(csv.reader(stream))[line - 1][column]
            with table.open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream, lineterminator="\n").writerows(rows)
    rows = read_back(path, {"students": 2, "grades": 2})
    assert rows["students"] == [dict(id=1, name="Alice", active=True), dict(id=2, name="Bob", active=False)]
    assert rows["grades"] == [dict(student_id=1, score=92.5), dict(student_id=2, score=86)]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    assert frictionless.__version__ == "5.21.0"
    with tempfile.TemporaryDirectory() as work:
        dispatch(Path(work))
        school(Path(work))
