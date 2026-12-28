"""Exercise the explicit v1 file and CSV import paths. No dependencies unless --reference."""
import argparse
import csv
from importlib.metadata import version
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile

CLI = Path(__file__).resolve().with_name("cli.mjs")


def run(root, *args, success=True, error=None):
    p = subprocess.run(["node", CLI, *args], cwd=root, capture_output=True, encoding="utf-8")
    if (p.returncode == 0) != success or p.returncode not in (0, 1, 2):
        raise RuntimeError((args, p.returncode, p.stdout[:350], p.stderr[:350]))
    if error:
        assert p.returncode == 1, p
        result = json.loads(p.stdout)
        assert not result["ok"] and [e["code"] for e in result["errors"]] == [error], result
    if success:
        result = json.loads(p.stdout)
        assert result["ok"], result
        return result


def check(root, reference):
    if reference:
        from frictionless import Package, Resource
        assert version("frictionless") == "5.21.0"
    data = root / ".hidden"
    data.mkdir()
    path = ".hidden/data.csv"
    source = root / path
    source.write_bytes(b"id\n1\n")
    schema = {"fields": [{"name": "id", "type": "integer"}]}
    doc = root / "datapackage.json"

    def package(location, rules=schema):
        doc.write_text(json.dumps({"resources": [{"name": "data", "path": location, "schema": rules}]}),
                       encoding="utf-8")

    package(path)
    validate = ["validate", doc.name]
    grant = ["--bind-hidden", path]
    assert run(root, *validate)["resources"][0]["rows"] == 1
    assert run(root, *validate, *grant)["resources"][0]["rows"] == 1
    if reference:
        assert Package(str(doc)).validate().valid
    for flags in (["--bind-hidden", ".hidden/unknown.csv"], grant + grant,
                  grant + ["--allow-remote"], grant + ["--profile-schemas", "unused.json"]):
        run(root, *validate, *flags, success=False)
    run(root, "export", doc.name, "unwanted", *grant, success=False)
    assert not (root / "unwanted").exists()
    (data / "s.json").write_text(json.dumps(schema), encoding="utf-8")
    package(path, ".hidden/s.json")
    assert run(root, *validate)["resources"][0]["rows"] == 1
    # An explicit grant list must be exhaustive even for otherwise safe paths.
    run(root, *validate, *grant, success=False)
    both = grant + ["--bind-hidden", ".hidden/s.json"]
    run(root, *validate, *both)
    source.write_bytes(b"id\ninvalid\n")
    run(root, *validate, *both, success=False)
    package(["__mf_bound__/0/data.csv", path])
    run(root, *validate, *grant, success=False)
    if os.name != "nt":
        outside = root.parent / "outside.csv"
        outside.write_bytes(b"id\n2\n")
        (data / "escape.csv").symlink_to(outside)
        package(".hidden/escape.csv")
        run(root, *validate, "--bind-hidden", ".hidden/escape.csv", success=False)

    normalize = ["csv", "normalize", "raw.csv", "clean.csv"]
    raw, clean = root / "raw.csv", root / "clean.csv"
    recover = "--recover-quotes"
    for record, reason in [('1,"甲😀"x\r\n', "trailing-text"), ('1,"甲\r\n乙', "unclosed-quote")]:
        text = "id,n\r\n" + record
        raw.write_bytes(text.encode())
        try:
            list(csv.reader(io.StringIO(text, newline=""), strict=True))
        except csv.Error:
            pass
        else:
            raise AssertionError(record)
        run(root, *normalize, success=False)
        assert not clean.exists()
        result = run(root, *normalize, recover)
        assert result["needsReview"] and result["repairCount"] == 1
        assert result["repairs"] == [dict(reason=reason, startLine=2, endLine=2 + int("乙" in text), field=2)]
        with clean.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream, strict=True))
        assert rows == list(csv.reader(io.StringIO(text, newline="")))
        if reference:
            values = [Resource(str(f)).read_rows()[0].to_dict() for f in (raw, clean)]
            assert values[0] == values[1] == {"id": 1, "n": rows[1][1]}, values
        # Exercise validation directly on the original bytes. An exact enum
        # checks the recovered value, including embedded physical newlines.
        field = dict(name="n", type="string", constraints=dict(enum=[rows[1][1]]))
        package(raw.name, dict(fields=[*schema["fields"], field]))
        if reference:
            assert Package(str(doc)).validate().valid
        for mode in ("validate", "validate-external"):
            for flags in ([], ["--strict"], ["--compat-frictionless"]):
                run(root, mode, doc.name, *flags, success=False, error="csv")
            report = run(root, mode, doc.name, "--reference-frictionless")
            assert report["resources"][0]["rows"] == 1 and report["warning_count"] == 1, report
            stats = report["csvRecovery"]
            extra = int("乙" in text)
            assert stats["repairCount"] == stats["affectedParts"] == stats["outputDataRows"] == 1
            assert stats["complete"] and stats["inputPhysicalLines"] == 2 + extra
            assert stats["possibleAbsorbedLines"] == extra and stats["possibleRowLoss"] is bool(extra)
            warning, = report["warnings"]
            assert (warning["row"], warning["field"], warning["code"]) == (1, "n", "csv-" + reason), report
            assert warning["source"] == dict(path=raw.name, startLine=2, endLine=2 + int("乙" in text)), report
        field["constraints"]["enum"] = ["different"]
        package(raw.name, dict(fields=[*schema["fields"], field]))
        for mode in ("validate", "validate-external"):
            run(root, mode, doc.name, "--reference-frictionless", success=False, error="enum")
        original = clean.read_bytes()
        run(root, *normalize, recover, success=False)
        assert original == clean.read_bytes() and text.encode() == raw.read_bytes()
        clean.unlink()
    for bad in (b'a,b\n1,a"b\n', b'a,b\n1,2,3\n'):
        raw.write_bytes(bad)
        run(root, *normalize, recover, success=False)
        assert not clean.exists()
    raw.write_bytes(b'id,n\n' + b'1,"a"b\n' * 25)
    audit = run(root, *normalize, recover)
    assert audit["repairCount"] == 25 and len(audit["repairs"]) == 20
    clean.unlink()
    raw.write_bytes(b'id,n\n1,"a""b"\n')
    audit = run(root, *normalize, recover)
    assert not audit["needsReview"] and not audit["repairs"] and not audit["repairCount"]
    return dict(hidden_file=True, external_schema=True, quote_cases=2,
                audit_limit=20, reference=version("frictionless") if reference else None)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--reference", action="store_true")
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    options = args.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder) / "package"
        directory.mkdir()
        print(json.dumps(check(directory, options.reference)))
