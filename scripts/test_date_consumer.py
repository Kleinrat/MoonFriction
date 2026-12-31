"""Run the date example against an isolated workspace or the pinned Mooncakes package."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/date-consumer"
MODULE = "Kleinrat/frictionless"
RELEASE = "0.46.0"
TARGETS = ("js", "wasm-gc", "native")


def version(package):
    manifest = (package / "moon.mod").read_text(encoding="utf-8")
    if not re.search(rf'^name\s*=\s*"{re.escape(MODULE)}"\s*$', manifest, re.M):
        raise RuntimeError(f"Unexpected module in {package}")
    return re.search(r'^version\s*=\s*"([^"]+)"', manifest, re.M)[1]


def exercise(work, published, targets, prove_regression):
    consumer = work / "consumer"
    consumer.mkdir()
    for name in ("moon.mod", "moon.pkg", "main.mbt"):
        shutil.copyfile(EXAMPLE / name, consumer / name)

    if published:
        package = consumer / ".mooncakes" / MODULE
        origin = "registry"
        expected = RELEASE
    else:
        package = work / "library"
        package.mkdir()
        shutil.copyfile(ROOT / "moon.mod", package / "moon.mod")
        shutil.copytree(ROOT / "src/core", package / "src/core")
        (work / "moon.work").write_text('members = ["consumer", "library"]\n', encoding="utf-8")
        origin = "local"
        expected = version(package)

    def moon(*args):
        return subprocess.check_output(["moon", *args], cwd=consumer, encoding="utf-8")

    graph = json.loads(moon("tree", "--json"))
    dependency, = [m for m in graph["modules"] if m["name"] == MODULE]
    if dependency["source"]["kind"] != origin or dependency["version"] != expected:
        raise RuntimeError(f"Expected {origin} {MODULE}@{expected}, found {dependency}")
    if not published and not package.samefile(dependency["source"]["path"]):
        raise RuntimeError(f"Wrong workspace library: {dependency}")
    moon("check", ".", "--target", targets[0])
    if version(package) != expected:
        raise RuntimeError(f"Unexpected installed manifest in {package}")
    print(f"{origin} {MODULE}@{expected}", flush=True)

    if prove_regression:
        # Only damage the disposable workspace, then prove a compiled but
        # incorrect reader fails on the original witness before restoring it.
        matcher = package / "src/core/temporal_formats.mbt"
        original = matcher.read_bytes()
        call = b"temporal_unicode_literal_code(code)"
        if original.count(call) != 1:
            raise RuntimeError("Update the date matcher mutation")
        try:
            matcher.write_bytes(original.replace(call, b"if code == 201 { code } else { " + call + b" }"))
            moon("build", ".", "--target", "js", "--frozen")
            result = subprocess.run(["moon", "run", ".", "--target", "js", "--frozen"],
                                    cwd=consumer, encoding="utf-8", capture_output=True)
            if not result.returncode or "capital-e" not in result.stdout + result.stderr:
                raise RuntimeError("The consumer missed the broken Unicode matcher")
            print("Detected capital-e regression in the disposable library", flush=True)
        finally:
            matcher.write_bytes(original)

    for target in targets:
        print(f"moon run . --target {target} --frozen", flush=True)
        output = moon("run", ".", "--target", target, "--frozen")
        print(output, end="", flush=True)
        if len(output.splitlines()) != 7 or output.count("date-week-ambiguous") != 2:
            raise RuntimeError(f"Incomplete {target} date report")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", action="store_true", help=f"resolve {MODULE}@{RELEASE} from Mooncakes")
    parser.add_argument("--target", choices=TARGETS, help="run a single backend instead of all three")
    parser.add_argument("--prove-regression", action="store_true", help="also check an intentionally broken local copy")
    args = parser.parse_args()
    if args.published and args.prove_regression:
        parser.error("mutation requires a disposable local library")
    with tempfile.TemporaryDirectory(prefix="date-consumer-") as directory:
        exercise(Path(directory), args.published, [args.target] if args.target else TARGETS, args.prove_regression)


if __name__ == "__main__":
    main()
