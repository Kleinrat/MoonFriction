#!/usr/bin/env python3
"""Path-policy regression: hidden folders, hidden files, dot segments, POSIX colon names.

Use --reference to read back v1 exports with Frictionless. Traversal, private
locations and outside symlinks are tested only with the local validator.
"""
import argparse
import json
import os
import subprocess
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
        modes = [(command, flags)
                 for command in ("validate", "validate-external")
                 for flags in ([], ["--strict"], ["--compat-frictionless"], ["--reference-frictionless"])]
        for command, flags in modes:
            code, report, out, err = run_cli(command, hidden, *flags)
            expect(code == 0 and report["ok"] and report["resources"][0]["rows"] == 1,
                   f"{command} {flags} must read the safe hidden path", out + err)
        code, report, out, err = run_cli("inspect", hidden)
        expect(code == 0 and report["ok"], "inspect must accept a safe hidden directory", out + err)
        for command in ("export-package", "export"):
            destination = root / ("hidden-" + command)
            code, _, out, err = run_cli(command, hidden, destination)
            expect(code == 0, command + " failed on safe hidden path", out + err)
            expect((destination / ".hidden/events.csv").read_bytes() ==
                   (hidden.parent / ".hidden/events.csv").read_bytes(), "hidden file bytes changed")
            if args.reference:
                import frictionless

                readback = frictionless.Package(str(destination / "datapackage.json")).validate()
                expect(readback.valid, command + " hidden path Frictionless readback failed")

        write(root / "outside.csv", "day\n2024年02月29日\n")
        for name, path in [("traversal", "../outside.csv"), ("git", ".git/events.csv"),
                           ("ssh", "data/.ssh/events.csv"), ("env", ".env/events.csv")]:
            unsafe = package(root, name, {"name": "events", "path": path, "schema": DATE_SCHEMA}, {})
            for command, flags in modes:
                code, report, out, err = run_cli(command, unsafe, *flags)
                expect(code == 1 and any(e["code"] == "descriptor" and e["field"] == "path/data"
                                         for e in report["errors"]),
                       f"{command} {flags} must reject {path} at descriptor level", out + err)
            for command in ("export-package", "export"):
                destination = root / (name + "-" + command)
                code, _, out, err = run_cli(command, unsafe, destination)
                expect(code != 0 and not destination.exists(), "exported " + path, out + err)

        if not windows:
            escape = package(root, "escape", {"name": "events", "path": ".hidden/link.csv",
                                               "schema": DATE_SCHEMA}, {})
            (escape.parent / ".hidden").mkdir()
            private = escape.parent / ".ssh/events.csv"
            write(private, "day\n2024年02月29日\n")
            link = escape.parent / ".hidden/link.csv"
            for target, reason in [(root / "outside.csv", "escapes package directory"),
                                   (private, "Invalid resolved package path")]:
                link.symlink_to(target)
                for command, flags in modes:
                    code, _, out, err = run_cli(command, escape, *flags)
                    expect(code == 2 and reason in out + err,
                           f"{command} {flags} must reject a symlink to {target}", out + err)
                link.unlink()

        hidden_schema = package(root, "hidden-schema", {
            "name": "events", "path": "data/events.csv", "schema": ".hidden/schema.json",
        }, {"data/events.csv": "day\n2024年02月29日\n", ".hidden/schema.json": json.dumps(DATE_SCHEMA)})
        code, report, out, err = run_cli("validate", hidden_schema)
        expect(code == 0 and report["ok"] and report["resources"][0]["rows"] == 1,
               "safe hidden schema must resolve", out + err)
        code, report, out, err = run_cli("inspect-package", hidden_schema)
        expect(code == 0 and report["ok"], "inspect-package must accept a safe hidden schema", out + err)

        hidden_dialect = package(root, "hidden-dialect", {
            "name": "events", "path": "data/events.csv", "schema": DATE_SCHEMA, "dialect": ".hidden/dialect.json",
        }, {"data/events.csv": "day\n2024年02月29日\n", ".hidden/dialect.json": '{"delimiter":","}'})
        code, report, out, err = run_cli("validate", hidden_dialect)
        expect(code == 0 and report["ok"] and report["resources"][0]["rows"] == 1,
               "safe hidden dialect must resolve", out + err)

        hidden_shard = package(root, "hidden-shard", {
            "name": "events", "path": ["./data/part1.csv", ".hidden/part2.csv"], "schema": DATE_SCHEMA,
        }, {"data/part1.csv": "day\n2024年02月29日\n", ".hidden/part2.csv": "day\n2024年03月01日\n"})
        code, report, out, err = run_cli("validate", hidden_shard)
        expect(code == 0 and report["ok"] and report["resources"][0]["rows"] == 2,
               "all shards must be read, including the safe hidden path", out + err)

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

    print("Path policy: safe hidden paths and ./ accepted, private paths and traversal rejected")
    if args.reference:
        print("Path policy reference: Frictionless readback passed for safe hidden paths" +
              ("" if windows else " and POSIX colon paths"))


if __name__ == "__main__":
    main()
