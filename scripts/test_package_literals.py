"""Compare date literals and package-relative files at the public CLI boundary."""
from datetime import datetime
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import frictionless


def check_packages(work, cli):
    folder = work / "literals"
    (folder / "data").mkdir(parents=True)
    manifest = folder / "datapackage.json"
    csv = folder / "data/events.csv"
    cases = [
        ("control", "%Y-%m-%d", "2024-02-29", "data/events.csv", True),
        ("date", "%Y年%m月%d日", "2024年02月29日", "data/events.csv", True),
        ("repeated-slash", "%Y-%m-%d", "2024-02-29", "./data///./events.csv", True),
        ("path", "%Y-%m-%d", "2024-02-29", "./data/events.csv", True),
        ("both", "📅%Y年%m月%d日", "📅2024年02月29日", "./data/./events.csv", True),
        ("compact", "%Y%m%d", "2024229", "./data/./events.csv", True),
        ("compact-short", "%Y%m%d", "202412", "./data/events.csv", True),
        ("compact-ambiguous", "%Y%m%d", "2024129", "./data/events.csv", True),
        ("compact-day-first", "%d%m%Y", "322024", "./data/events.csv", True),
        ("compact-invalid", "%Y%m%d", "2023229", "./data/events.csv", False),
        ("calendar", "%Y年%m月%d日", "2023年02月29日", "./data/events.csv", False),
        ("literal", "%Y年%m月%d日", "2024年02月29号", "data/events.csv", False),
    ]
    for name, pattern, value, path, valid in cases:
        resource = {"name": "events", "path": path, "schema": {"fields": [
            {"name": "day", "type": "date", "format": pattern}]}}
        manifest.write_text(json.dumps({"resources": [resource]}), encoding="utf-8")
        csv.write_text("day\n" + value + "\n", encoding="utf-8")
        assert frictionless.Package(str(manifest)).validate().valid == valid, name
        actual = subprocess.run([*cli, "validate", manifest], capture_output=True, text=True)
        report = json.loads(actual.stdout)
        assert (actual.returncode, report["ok"]) == (int(not valid), valid), (name, report)
        if valid:
            assert report["resources"] == [{"name": "events", "rows": 1}], name
            dest = work / ("export-" + name)
            subprocess.run([*cli, "export", manifest, dest], capture_output=True, check=True)
            exported = frictionless.Package(str(dest / "datapackage.json"))
            assert exported.validate().valid and exported.resources[0].path == path, name
            assert exported.resources[0].read_rows()[0]["day"].isoformat() == datetime.strptime(value, pattern).date().isoformat(), name
        else:
            assert any(e["code"] == "type" and e["row"] == 1 for e in report["errors"]), report

    # Exercise both descriptor loaders and copying of external schema and dialect files.
    csv.write_text("day\n2024年02月29日\n", encoding="utf-8")
    schema = {"fields": [{"name": "day", "type": "date", "format": "%Y年%m月%d日"}]}
    (folder / "data/schema.json").write_text(json.dumps(schema), encoding="utf-8")
    (folder / "dialect.json").write_text('{"delimiter": ","}', encoding="utf-8")
    resource = {"name": "events", "path": "./data/events.csv",
                "schema": "./data//./schema.json", "dialect": "./dialect.json"}
    manifest.write_text(json.dumps({"resources": [resource]}), encoding="utf-8")
    for command in ["inspect", "inspect-package", "validate"]:
        actual = subprocess.run([*cli, command, manifest], capture_output=True, check=True)
        assert json.loads(actual.stdout)["ok"], command
    dest = work / "external-refs"
    subprocess.run([*cli, "export-package", manifest, dest], check=True, capture_output=True)
    for path in [resource["schema"], resource["dialect"], resource["path"]]:
        assert (dest / path).read_bytes() == (folder / path).read_bytes(), path
    assert json.loads((dest / "datapackage.json").read_text())["resources"] == [resource]
    assert frictionless.Package(str(dest / "datapackage.json")).validate().valid
    print("Unicode date literals and relative paths: CLI import, validation and external readback agree")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check_packages(Path(directory), ["node", str(Path(__file__).with_name("cli.mjs"))])
