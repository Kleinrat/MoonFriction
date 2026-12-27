"""Read unmodified Frictionless 5.21.0 exports with both CLIs and both storage modes.

Build the JS and native tools first. Run with --binary PATH and optionally
--reference-python PATH pointing to a Python 3.12 environment with Frictionless.
"""
import argparse
import csv
from importlib.metadata import version
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


CLI = Path(__file__).with_name("cli.mjs").resolve()
KEY = ["id", "label"]
ROWS = [(1, "西岸"), (2, '北；"港'), (3, '东；「"\r\n码头🎯')]
QUOTED = dict(header=True, commentChar="#", delimiter="；", quoteChar="「", doubleQuote=True,
              lineTerminator="\r\n", skipInitialSpace=True, nullSequence="NA")
ESCAPED = dict(header=False, delimiter="；", escapeChar="§", doubleQuote=False,
               name="ports/escaped", title="港口表", description="Exported CSV dialect")
# Input encoding, Python codec / expected serialized encoding, source dialect.
CASES = [
    ("UTF-8", "utf-8-sig", {}),
    ("UTF-16LE", "utf-16-le", {}),
    ("UTF-16BE", "utf-16-be", {}),
    *(("UTF-8", codec, {"delimiter": delimiter})
      for delimiter in (";", "；") for codec in ("utf-8", "utf-8-sig")),
    ("UTF-8", "utf-8", QUOTED),
    ("UTF-8", "utf-8", ESCAPED),
    ("UTF-8", "utf-8-sig", QUOTED),
]


def check(ok, details):
    if not ok:
        raise AssertionError(details)


def write_rows(path, rows, encoding="utf-8", dialect=None):
    dialect = dialect or {}
    options = dict(delimiter=dialect.get("delimiter", ","), quotechar=dialect.get("quoteChar", '"'),
                   escapechar=dialect.get("escapeChar"), doublequote=dialect.get("doubleQuote", True),
                   skipinitialspace=dialect.get("skipInitialSpace", False))
    header = dialect.get("header", True)
    comment = dialect.get("commentChar")
    with path.open("w", encoding=encoding, newline="") as stream:
        writer = csv.writer(stream, **options, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        if header:
            writer.writerow(KEY)
        if comment:
            stream.write(comment + " source\r\n")
        writer.writerows(rows)
    with path.open(encoding=encoding, newline="") as stream:
        reader = csv.reader(stream, **options, strict=True)
        if header:
            check(next(reader) == KEY, path)
        if comment:
            check(next(reader) == [comment + " source"], path)
        for number, label in rows:
            start = reader.line_num + 1
            check(next(reader) == [str(number), label], path)
        check(next(reader, None) is None, path)
        return dict(path=path.name, startLine=start, endLine=reader.line_num)


def prepare(folder, encoding, codec, dialect):
    fields = [dict(name="id", type="integer"), dict(name="label", type="string")]
    parent = dict(name="parent", path=["a.csv", "b.csv"], format="csv",
                  schema=dict(fields=fields, primaryKey=KEY))
    foreign = dict(fields=KEY, reference=dict(resource="parent", fields=KEY))
    child = dict(name="child", path="child.csv", format="csv", encoding=encoding,
                 schema=dict(fields=fields, foreignKeys=[foreign]))
    if dialect:
        child["dialect"] = dialect
    write_rows(folder / "a.csv", ROWS[:2])
    write_rows(folder / "b.csv", ROWS[2:])
    write_rows(folder / child["path"], ROWS, codec, dialect)
    source = folder / "source.json"
    source.write_text(json.dumps(dict(resources=[parent, child]), ensure_ascii=False), encoding="utf-8")
    return source


def reference(path, rows, dialect):
    from frictionless import Package

    package = Package(str(path))
    report = package.validate().to_descriptor()
    errors = [(t["name"], e["type"], e.get("rowNumber")) for t in report["tasks"] for e in t["errors"]]
    physical = len(rows) + int(dialect.get("header", True)) + int("commentChar" in dialect)
    expected = [] if rows == ROWS else [("child", "foreign-key", physical)]
    check(not report["errors"] and report["valid"] == (not expected) and errors == expected, report)
    for name, wanted in [("parent", ROWS), ("child", rows)]:
        actual = [(row["id"], row["label"]) for row in package.get_resource(name).read_rows()]
        check(actual == wanted, (path, name, actual))
    return package


def inspect_export(path, codec, dialect):
    parent, child = json.loads(path.read_bytes())["resources"]
    check(parent["scheme"] == "multipart" and parent["extrapaths"] == ["b.csv"], parent)
    check(child["encoding"] == codec, child)
    if dialect:
        metadata = ("header", "commentChar", "name", "title", "description")
        outer = {k: v for k, v in dialect.items() if k in metadata}
        nested = {k: v for k, v in dialect.items() if k not in outer}
        check(child["dialect"] == dict(**outer, csv=nested), child)


def validate(binary, manifest, span, failures):
    modes = {
        "native": [binary, "validate", manifest],
        "native-external": [binary, "validate", manifest, "--external", "--temp-dir", manifest.parent],
        "node": ["node", CLI, "validate", manifest],
        "node-external": ["node", CLI, "validate-external", manifest, "--temp-dir", manifest.parent],
    }
    counts = [dict(name=name, rows=len(ROWS)) for name in ("parent", "child")]
    expected = [] if span is None else [("foreign-key", "child", "id, label", len(ROWS), span)]
    for host, command in modes.items():
        env = {**os.environ, "PATH": ""} if host.startswith("native") else None
        proc = subprocess.run(command, cwd=manifest.parent, capture_output=True, text=True,
                              encoding="utf-8", env=env, timeout=30)
        raw = proc.stdout.strip() or proc.stderr.strip()
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        actual = [(e.get("code"), e.get("resource"), e.get("field"), e.get("row"), e.get("source"))
                  for e in data.get("errors", [])]
        ok = (proc.returncode == int(bool(expected)) and data.get("ok") is (not expected)
              and data.get("resources") == counts and "errors" in data and actual == expected)
        if host != "node":
            ok = ok and data.get("complete") is True and data.get("error_count") == len(expected)
        if not ok:
            phase = manifest.stem + ("-orphan" if span else "")
            failures.append(f"{manifest.parent.name}/{phase} {host} exit={proc.returncode} "
                            f"expected={expected} got={' '.join(raw.split())[:400]}")


def run(binary):
    check(version("frictionless") == "5.21.0", "Install frictionless==5.21.0 for reference exports")
    failures = []
    with tempfile.TemporaryDirectory(prefix="moonfriction-reexport-") as tmp:
        for case, (encoding, codec, dialect) in enumerate(CASES):
            style = "quote" if "quoteChar" in dialect else "escape" if dialect else "default"
            folder = Path(tmp) / f"{case}-{codec}-{style}"
            folder.mkdir()
            source = prepare(folder, encoding, codec, dialect)
            export = folder / "reexport.json"
            reference(source, ROWS, dialect).to_json(str(export))
            inspect_export(export, codec, dialect)
            reference(export, ROWS, dialect)
            validate(binary, source, None, failures)
            validate(binary, export, None, failures)
            # Both components exist separately. Only the composite reference is invalid.
            broken = [*ROWS[:-1], (ROWS[0][0], ROWS[-1][1])]
            span = write_rows(folder / "child.csv", broken, codec, dialect)
            reference(export, broken, dialect)
            validate(binary, source, span, failures)
            validate(binary, export, span, failures)
    if failures:
        raise SystemExit("\n".join(failures) + f"\n{len(failures)} validation failures")
    print(f"PASS  {len(CASES)} Frictionless 5.21.0 packages before and after export, "
          "including multiline foreign-key mutations on all four CLI paths")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--reference-python", type=Path)
    options = parser.parse_args()
    if options.reference_python:
        command = [options.reference_python, "-I", "-B", Path(__file__).resolve(),
                   "--binary", options.binary.resolve()]
        sys.exit(subprocess.call(command))
    run(options.binary.resolve())
