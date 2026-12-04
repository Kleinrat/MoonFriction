#!/usr/bin/env python3
"""Path-policy regression: hidden folders, hidden files, dot segments, POSIX colon names.

Runs the public CLI from the repository root. With --reference, reads a colon-path
export back with Frictionless. This test does not treat Frictionless as the oracle
for hidden folders: the glossary forbids them, while Frictionless 5.21.0 accepts them.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts/cli.mjs"
NODE = os.environ.get("NODE", "node")
DATE_SCHEMA = {"fields": [{"name": "day", "type": "date", "format": "%Y年%m月%d日"}]}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def run_cli(*args):
    result = subprocess.run(
        [NODE, str(CLI), *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
    )
    try:
        report = json.loads(result.stdout)
    except Exception:
        report = None
    return result.returncode, report, result.stdout, result.stderr


def package(root, name, resource, files):
    directory = root / name
    directory.mkdir(parents=True)
    for relative, text in files.items():
        write(directory / relative, text)
    write(directory / "datapackage.json", json.dumps({"name": name, "resources": [resource]}, ensure_ascii=False, indent=2) + "\n")
    return directory / "datapackage.json"


def expect(condition, message, detail=None):
    if not condition:
        raise AssertionError(message + (("\n" + detail) if detail else ""))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", action="store_true")
    args = parser.parse_args()
    windows = os.name == "nt"
    with tempfile.TemporaryDirectory(prefix="moonfriction-paths-") as temp:
        root = Path(temp)

        hidden = package(root, "hidden", {
            "name": "events", "path": ".hidden/events.csv", "schema": DATE_SCHEMA,
        }, {".hidden/events.csv": "day\n2024年02月29日\n"})
        code, report, out, err = run_cli("validate", hidden)
        expect(code == 1, "hidden resource path must be rejected", out + err)
        expect(report and report.get("ok") is False, "hidden resource report", out + err)
        expect(any(e.get("code") == "descriptor" and e.get("field") == "path/data" for e in report.get("errors", [])),
               "hidden resource diagnostic", out + err)
        code, report, out, err = run_cli("inspect", hidden)
        expect(code == 1 and report and report.get("ok") is False,
               "inspect must reject hidden resource path", out + err)
        destination = root / "hidden-export"
        code, _, out, err = run_cli("export-package", hidden, destination)
        expect(code != 0, "hidden resource must not export-package", out + err)
        expect(not (destination / ".hidden/events.csv").exists(), "hidden file copied by export-package")
        destination = root / "hidden-table-export"
        code, _, out, err = run_cli("export", hidden, destination)
        expect(code != 0 and not (destination / ".hidden/events.csv").exists(), "hidden resource must not export", out + err)

        hidden_schema = package(root, "hidden-schema", {
            "name": "events", "path": "data/events.csv", "schema": ".hidden/schema.json",
        }, {"data/events.csv": "day\n2024年02月29日\n", ".hidden/schema.json": json.dumps(DATE_SCHEMA)})
        code, report, out, err = run_cli("validate", hidden_schema)
        expect(code == 1 and any(e.get("field") == "schema" for e in (report or {}).get("errors", [])),
               "hidden external schema must be rejected", out + err)
        code, report, out, err = run_cli("inspect-package", hidden_schema)
        expect(code == 1 and report and report.get("ok") is False,
               "inspect-package must reject hidden schema", out + err)

        hidden_dialect = package(root, "hidden-dialect", {
            "name": "events", "path": "data/events.csv", "schema": DATE_SCHEMA, "dialect": ".hidden/dialect.json",
        }, {"data/events.csv": "day\n2024年02月29日\n", ".hidden/dialect.json": '{"delimiter":","}'})
        code, report, out, err = run_cli("validate", hidden_dialect)
        expect(code == 1 and any(e.get("field") == "dialect" for e in (report or {}).get("errors", [])),
               "hidden dialect must be rejected", out + err)

        hidden_shard = package(root, "hidden-shard", {
            "name": "events", "path": ["./data/part1.csv", ".hidden/part2.csv"], "schema": DATE_SCHEMA,
        }, {"data/part1.csv": "day\n2024年02月29日\n", ".hidden/part2.csv": "day\n2024年03月01日\n"})
        code, report, out, err = run_cli("validate", hidden_shard)
        expect(code == 1 and any(e.get("field") == "path/data" for e in (report or {}).get("errors", [])),
               "hidden shard must be rejected", out + err)

        hidden_file = package(root, "hidden-file", {
            "name": "events", "path": ".hidden.csv", "schema": DATE_SCHEMA,
        }, {".hidden.csv": "day\n2024年02月29日\n"})
        code, report, out, err = run_cli("validate", hidden_file)
        expect(code == 0 and report and report.get("ok") is True, "final hidden file is allowed", out + err)

        dots = package(root, "dots", {
            "name": "events", "path": "./data/./events.csv", "schema": DATE_SCHEMA,
        }, {"data/events.csv": "day\n2024年02月29日\n"})
        code, report, out, err = run_cli("validate", dots)
        expect(code == 0 and report and report.get("ok") is True, "dot segments are allowed", out + err)

        colon = package(root, "colon", {
            "name": "events", "path": "data/events:2024.csv", "schema": DATE_SCHEMA,
        }, {} if windows else {"data/events:2024.csv": "day\n2024年02月29日\n"})
        code, report, out, err = run_cli("validate", colon)
        if windows:
            expect(code == 2 and "Windows host" in (out + err), "colon path must be a clear Windows host error", out + err)
        else:
            expect(code == 0 and report and report.get("ok") is True, "colon POSIX path must be accepted", out + err)
            target = root / "colon-export"
            code, _, out, err = run_cli("export", colon, target)
            expect(code == 0, "colon POSIX path must export", out + err)
            exported = json.loads((target / "datapackage.json").read_text(encoding="utf-8"))
            expect(exported["resources"][0]["path"] == "data/events:2024.csv", "colon path preserved", out)
            expect((target / "data/events:2024.csv").read_bytes() == (root / "colon/data/events:2024.csv").read_bytes(),
                   "colon file bytes preserved")
            if args.reference:
                import frictionless

                reference = frictionless.Package(str(target / "datapackage.json")).validate()
                expect(reference.valid, "Frictionless readback of colon export failed")

        colon_schema = package(root, "colon-schema", {
            "name": "events", "path": "data/events.csv", "schema": "data/schema:2024.json",
        }, {"data/events.csv": "day\n2024年02月29日\n",
            **({} if windows else {"data/schema:2024.json": json.dumps(DATE_SCHEMA)})})
        code, report, out, err = run_cli("validate", colon_schema)
        if windows:
            expect(code == 2 and "Windows host" in (out + err), "colon schema must be a clear Windows host error", out + err)
        else:
            expect(code == 0 and report and report.get("ok") is True, "colon schema path must be accepted", out + err)

        for name, path in [("uri-like", "events:2024.csv"), ("drive", "C:/data.csv")]:
            bad = package(root, name, {"name": "events", "path": path, "schema": DATE_SCHEMA}, {})
            code, report, out, err = run_cli("validate", bad)
            expect(code == 1 and any(e.get("field") == "path/data" for e in (report or {}).get("errors", [])),
                   name + " must be rejected as a non-local path", out + err)

    print("Path policy: hidden folders rejected; hidden files and ./ allowed; POSIX colon names accepted; URI-like and drive forms rejected")
    if args.reference:
        print("Path policy reference: Frictionless readback of a colon export passed; hidden-folder acceptance is a known reference gap")


if __name__ == "__main__":
    main()
