"""Run the fixed compatibility corpus on a candidate and optional historical CLI (POSIX)."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

import frictionless

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "examples/exchange-regression/cases.json"


def write_package(folder, case):
    schema = dict(fields=[case["field"], dict(name="行号", type="integer")])
    name = case.get("path", "a.csv")
    resource = dict(name="a", path=name, schema=case.get("schema_path", schema))
    for relative, data in [("datapackage.json", dict(resources=[resource])), (case.get("schema_path"), schema)]:
        if relative:
            file = folder / relative
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    file = folder / name
    file.parent.mkdir(exist_ok=True, parents=True)
    with file.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["值", "行号"])
        for n, value in enumerate(case["values"], 1):
            writer.writerow([value, n])
    return folder / "datapackage.json"


def differences(cli, package, case):
    proc = subprocess.run(["node", cli, "validate", package], capture_output=True)
    result = json.loads(proc.stdout)
    if proc.returncode != int(not result["ok"]):
        raise RuntimeError((case["name"], proc.returncode, proc.stderr))
    errors = [[e["code"], e["row"]] for e in result["errors"]]
    if result["ok"] != case["accepted"]:
        kind = "false_accept" if result["ok"] else "false_reject"
    elif not result["ok"] and (not any(row > 0 for _, row in errors)
                               or ("diagnostic" in case and case["diagnostic"] not in errors)):
        kind = "wrong_diagnostic"
    else:
        return None
    return dict(name=case["name"], kind=kind, errors=errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "scripts/cli.mjs")
    parser.add_argument("--baseline-cli", type=Path)
    args = parser.parse_args()
    if frictionless.__version__ != "5.21.0":
        parser.error("install scripts/requirements-reference.txt")
    cases = json.loads(CASES.read_bytes())
    tools = {"candidate": args.cli.resolve()}
    if args.baseline_cli:
        tools["baseline"] = args.baseline_cli.resolve()
    changes = {name: [] for name in tools}
    for case in cases:
        with tempfile.TemporaryDirectory() as tmp:
            package = write_package(Path(tmp), case)
            reference = frictionless.Package(str(package)).validate()
            if "authority" in case:
                # The reference accepts incompatible GeoJSON defining members.
                # RFC 7946 §7.1 independently forbids each of these inputs.
                if not (case["authority"] == "RFC 7946 §7.1" and not case["accepted"] and
                        case["field"]["type"] == "geojson" and reference.valid):
                    raise ValueError(case["name"])
            elif reference.valid != case["accepted"]:
                raise ValueError((case["name"], reference))
            for name, cli in tools.items():
                diff = differences(cli, package, case)
                if diff:
                    changes[name].append(diff)
    print(json.dumps(dict(cases=len(cases), sha256=hashlib.sha256(CASES.read_bytes()).hexdigest(),
                          reference=frictionless.__version__, differences=changes), ensure_ascii=False, indent=2))
    if changes["candidate"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
