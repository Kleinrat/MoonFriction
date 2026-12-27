"""Build a standalone MoonBit consumer and verify its evidence without the CLI."""

import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/embedded-audit"
MODULE = "Kleinrat/frictionless"
RELEASE = "0.45.1"


def version(package, name):
    manifest = (package / "moon.mod").read_text(encoding="utf-8")
    if not re.search(rf'^name\s*=\s*"{re.escape(name)}"\s*$', manifest, re.M):
        raise ValueError(f"Expected module {name} in {package}")
    return re.search(r'^version\s*=\s*"([^"]+)"', manifest, re.M)[1]


def build(work, local):
    consumer = work / "consumer"
    shutil.copytree(EXAMPLE, consumer, ignore=shutil.ignore_patterns("_build", ".mooncakes"))
    members = ["consumer"]
    if local:
        package = work / "frictionless"
        package.mkdir()
        shutil.copyfile(local / "moon.mod", package / "moon.mod")
        shutil.copytree(local / "src", package / "src")
        members.append("frictionless")
    (work / "moon.work").write_text(f"members = {json.dumps(members)}\n", encoding="utf-8")
    subprocess.run(["moon", "check", ".", "--target", "native"], cwd=consumer, check=True)
    registry = work / ".mooncakes"
    if local:
        if (registry / MODULE).exists():
            raise RuntimeError("Unexpected registry copy during local build")
    else:
        package = registry / MODULE
    resolved = version(package, MODULE)
    if not local and resolved != RELEASE:
        raise RuntimeError(f"Expected Mooncakes {RELEASE}, resolved {resolved}")
    if version(registry / "gmlewis/sha256", "gmlewis/sha256") != "0.18.3":
        raise RuntimeError("Unexpected SHA-256 provider version")
    result = subprocess.run(
        ["moon", "run", "main", "--target", "native", "--build-only", "--frozen"],
        cwd=consumer, stdout=subprocess.PIPE, text=True, check=True,
    )
    executable, = json.loads(result.stdout)["artifacts_path"]
    return Path(executable).resolve(), resolved


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def receipt(products, orders, revision):
    # Fixed two-file MFD1 fixture in canonical path order.
    children = sha(f"mfd1/leaf/{sha(orders)}/orders.csv") + sha(f"mfd1/leaf/{sha(products)}/products.csv")
    root = sha(f"mfd1/node/1/0/{children}")
    return sha(f"mfd1/receipt/2/{revision}/{root}")


def verify(report):
    products = "region,id,name\nnorth,1,rice\n"
    corrected = products + "north,001,tea\n"
    orders = 'order,region,sku,note\n101,north,1,gift\n102,north,001,"split\nparcel"\n'
    keys = {tuple(row[:2]) for row in list(csv.reader(io.StringIO(products)))[1:]}
    reader = csv.reader(io.StringIO(orders))
    next(reader)
    missing = []
    start = reader.line_num + 1
    for row in reader:
        if tuple(row[1:3]) not in keys:
            missing.append({"key": row[1:3], "lines": [start, reader.line_num], "master_lines": []})
        start = reader.line_num + 1
    orphan, = missing
    if report["failures"] or report["source"] != {"missing": orphan, "empty": 1, "matched_after": 2}:
        raise AssertionError(report)
    revision = report["revision"]
    branch = revision["receipt"]
    if (branch["parent_length"], branch["reused"], branch["restored"], branch["replayed"]) != (9, 3, 0, 6):
        raise AssertionError(branch)
    if (branch["prior"] != {"period": 3, "revision": 0}
            or branch["correction"] != {"period": 3, "revision": 1}
            or revision["continued"] != 10 or revision["states"] != [
                "recovered", "normal", "normal", "recurring", "recovered", "normal", "normal",
            ]):
        raise AssertionError(revision)
    if report["storage"] != {
        "recovered": receipt(products, orders, 1),
        "committed": receipt(corrected, orders, 2),
        "changed": 1,
    }:
        raise AssertionError(report["storage"])


def exercise(binary, sandbox):
    sandbox.mkdir()

    def run(*args, expected=0):
        result = subprocess.run(
            [binary, *args], cwd=sandbox, env={**os.environ, "PATH": ""},
            capture_output=True, encoding="utf-8", timeout=30,
        )
        if result.returncode != expected:
            raise AssertionError((args, result.returncode, result.stdout, result.stderr))
        return result.stdout

    report = json.loads(run())
    verify(report)
    wrong = json.loads(run("--expect-start", "4", expected=1))
    if (len(wrong["failures"]) != 1 or "lines 4-4, got 3-4" not in wrong["failures"][0]
            or wrong["source"] is not None or wrong["storage"] != report["storage"]
            or wrong["revision"] != report["revision"]):
        raise AssertionError(wrong)
    run("--expect-start", "invalid", expected=2)
    if json.loads(run("--expect-start", "3")) != report:
        raise AssertionError("Restored expectation did not reproduce the original report")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--local", type=Path, default=ROOT, help="local MoonFriction checkout (default)")
    mode.add_argument("--registry", action="store_true", help=f"require Mooncakes {RELEASE}")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="embedded-audit-") as directory:
        work = Path(directory)
        binary, resolved = build(work, None if args.registry else args.local)
        report = exercise(binary, work / "empty")
        print(json.dumps({
            "source": "Mooncakes" if args.registry else "local",
            "module": f"{MODULE}@{resolved}", "report": report,
            "exit_codes": {"valid": 0, "wrong_line": 1, "invalid_argument": 2, "restored": 0},
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
