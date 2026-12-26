"""Replay a geofield CSV through the native CLI and the local GitHub Action."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/producer"
COMMIT = "d83841bde9228159e64236457804795f653446a4"
URL = f"https://codeload.github.com/2515050243qyf/moonbit-geofield/legacy.tar.gz/{COMMIT}"
ARCHIVE_SHA256 = "1ced8feceb1e2102b476903157ddbd67721325e32e06e91e8c208760ca7d0dd5"
CSV_SHA256 = "c0a886d1d50b00191576f88f1768c8801ec46c451c5d0ade4096fb366bfc5fe0"


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"Expected {expected!r}, got {actual!r}")


def check_schema(data):
    schema = json.loads(data)
    check(schema.get("primaryKey"), "name")
    fields = schema["fields"]
    check([f["name"] for f in fields], ["lat", "lon", "elevation_m", "value", "name"])
    for field in fields:
        name = field["name"]
        check((name, field.get("type")), (name, "string" if name == "name" else "number"))
        rules = field.get("constraints", {})
        if rules.get("required") is not True:
            raise AssertionError(f"Expected {name} to be required")
        limit = {"lat": 90, "lon": 180}.get(name)
        if limit is not None:
            check((name, rules.get("minimum"), rules.get("maximum")), (name, -limit, limit))


def download():
    for attempt in range(3):
        try:
            with urlopen(URL, timeout=30) as stream:
                return stream.read(1024 * 1024)
        except OSError as error:
            if attempt == 2 or (isinstance(error, HTTPError) and error.code < 500):
                raise
            time.sleep(2 ** attempt)


def regenerate(work, archive):
    data = archive.read_bytes() if archive else download()
    check(hashlib.sha256(data).hexdigest(), ARCHIVE_SHA256)
    project = work / "geofield"
    project.mkdir()
    # Only root package sources and manifests. No hooks, paths or links from tar.
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as files:
        for entry in files:
            name = entry.name.partition("/")[2]
            if (entry.isfile() and re.fullmatch(r"moon\.(mod|pkg)|[a-z0-9_-]+\.mbt", name)
                    and not name.endswith("test.mbt")):
                (project / name).write_bytes(files.extractfile(entry).read())

    # Newer SDKs removed @strconv.from_str. Adapt two unused readers, never the writer.
    for name, old, new in [
        ("moon.pkg", b"core/strconv", b"core/string"),
        ("io.mbt", b"@strconv.from_str", b"@string.parse_double"),
        ("coefficients.mbt", b"@strconv.from_str", b"@string.parse_int"),
    ]:
        path = project / name
        original = path.read_bytes()
        check(original.count(old), 1)
        path.write_bytes(original.replace(old, new))
    demo = project / "demo"
    demo.mkdir()
    (demo / "main.mbt").write_bytes((EXAMPLE / "export.mbt.in").read_bytes())
    (demo / "moon.pkg").write_text(
        'import { "2515050243qyf/moonbit-geofield" @geo, }\n'
        'pkgtype(kind: "executable")\n', encoding="utf-8")
    return subprocess.check_output(
        ["moon", "run", "--target", "wasm-gc", "--frozen", "--warn-list", "-20-27", "demo"],
        cwd=project, timeout=120)


def finding(path):
    return {"code": "maximum", "row": 2, "field": "lat",
            "source": {"path": path, "startLine": 3, "endLine": 4}}


def native(binary, checkout, bad):
    for flags in ([], ["--external"]):
        result = subprocess.run(
            [binary, "validate-schema", "stations.schema.json", "stations.csv", *flags],
            cwd=checkout, capture_output=True, encoding="utf-8", timeout=30)
        check((result.returncode, result.stderr), (int(bad), ""))
        report = json.loads(result.stdout)
        check((report["complete"], report["ok"], report["error_count"]), (True, not bad, int(bad)))
        errors = [{key: e[key] for key in ("code", "row", "field", "source")} for e in report["errors"]]
        check(errors, [finding("stations.csv")] if bad else [])
        if not bad:
            check([r["rows"] for r in report["resources"]], [3])


def action(checkout, previous_bad, bad):
    introduced = int(bad and not previous_bad)
    persistent = int(bad and previous_bad)
    absent = int(previous_bad and not bad)
    # Keep the runner's command files separate from both the checkout and the parent job.
    with tempfile.TemporaryDirectory(dir=checkout.parent) as runner:
        output = Path(runner) / "output"
        env = {**os.environ, "GITHUB_WORKSPACE": str(checkout), "RUNNER_TEMP": runner,
               "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(Path(runner) / "summary"),
               "INPUT_SCHEMA": "stations.schema.json", "INPUT_CSV": "stations.csv",
               "INPUT_BASELINE": "baseline.csv", "INPUT_DIALECT": "", "INPUT_FAIL-ON": "new"}
        result = subprocess.run(["node", ROOT / "action/index.mjs"], cwd=checkout, env=env,
                                capture_output=True, encoding="utf-8", timeout=30)
        check((result.returncode, result.stderr), (introduced, ""))
        values = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
        counts = [int(values[k]) for k in ("errors", "introduced", "persistent", "absent")]
        check(counts, [int(bad), introduced, persistent, absent])
        report = json.loads(Path(values["report"]).read_text(encoding="utf-8"))
        check((report["complete"], report["ok"], report["policy"]), (True, not introduced, "new"))
        check(report["introduced"], [finding("stations.csv")] * introduced)
        check(report["persistent"], [finding("stations.csv")] * persistent)
        check(report["absent"], [finding("baseline.csv")] * absent)
        level = "error" if introduced else "warning"
        annotations = [s.split("::", 2)[1] for s in result.stdout.splitlines() if s.startswith("::")]
        check(annotations, [f"{level} title=MoonFriction / maximum,file=stations.csv,line=3,endLine=4"] * int(bad))
        return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--regenerate", action="store_true", help="download and run the pinned producer")
    source.add_argument("--archive", type=Path, help="run the producer from the same cached tar.gz")
    args = parser.parse_args()
    clean = (EXAMPLE / "stations.csv").read_bytes()
    check(hashlib.sha256(clean).hexdigest(), CSV_SHA256)
    schema = (EXAMPLE / "stations.schema.json").read_bytes()
    check_schema(schema)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        if args.regenerate or args.archive:
            check(regenerate(work, args.archive), clean)
        checkout = work / "checkout"
        checkout.mkdir()
        (checkout / "stations.schema.json").write_bytes(schema)
        # A downstream copy/paste puts longitude in the latitude column.
        check(clean.count(b"\n32.25,118.75,"), 1)
        broken = clean.replace(b"\n32.25,118.75,", b"\n118.75,118.75,")
        print(f"geofield {COMMIT} {'regenerated' if args.regenerate or args.archive else 'fixture'} {CSV_SHA256}")
        previous_bad = False
        for stage, bad in [("clean", False), ("introduced", True), ("persistent", True), ("restored", False)]:
            (checkout / "baseline.csv").write_bytes(broken if previous_bad else clean)
            (checkout / "stations.csv").write_bytes(broken if bad else clean)
            native(args.binary.resolve(), checkout, bad)
            counts = action(checkout, previous_bad, bad)
            print(f"{stage}: native={int(bad)} external={int(bad)} action={counts[1]} "
                  f"errors={counts[0]} introduced={counts[1]} persistent={counts[2]} absent={counts[3]}")
            previous_bad = bad


if __name__ == "__main__":
    main()
