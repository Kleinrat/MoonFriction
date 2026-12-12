"""Build and test a package locally. No publish, tag or registry writes."""
import argparse
from hashlib import sha256
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {
    "moon.mod", "moon.pkg", "README.md", "LICENSE", "NOTICE.md",
    "src/core/temporal.mbt", "src/core/mixed_package.mbt", "src/api/stream.mbt",
    "action/validator.mjs", "scripts/cli.mjs", "scripts/check_clock_exchange.py",
    "examples/indexed-monitor/stdio_chunks.c", "examples/indexed-monitor/main.mbt",
    "scripts/test_head_stream.py", "src/core/unicode_decimal.mbt",
    "examples/iris-correction/iris.zip", "examples/iris-correction/COPYING",
    "scripts/test_projection_chunks.py", "scripts/benchmark_index_cascade.py",
    "examples/iana-gate/run.py", "examples/iana-gate/main.mbt", "examples/iana-gate/moon.mod",
    "examples/iana-tzdb/countries.csv", "examples/iana-tzdb/memberships.csv",
}


def check_name(name):
    path = PurePosixPath(name)
    if (path.is_absolute() or path.as_posix() != name or "\\" in name or ":" in name
            or not path.parts or any(s.startswith(".") for s in path.parts)
            or set(path.parts) & {"_build", "work", "__pycache__", "node_modules"}
            or path.name.startswith("SIMULATED-USER-FEEDBACK-")
            or path.suffix in {".pyc", ".log"}):
        raise RuntimeError(f"Unexpected archive member: {name!r}")


def build(scratch):
    # The CLI writes its inventory to stderr on some toolchains. Ignore progress
    # messages by matching actual files. Do not interpret an empty list as success.
    inventory = subprocess.run(["moon", "package", "--list"], cwd=ROOT, check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    files = {s for s in inventory.stdout.splitlines()
             if s and not s.startswith(("/", "..")) and (ROOT / s).is_file()}
    if REQUIRED - files:
        raise RuntimeError(f"Package inventory incomplete. Check the source location and ignore rules: "
                           f"{sorted(REQUIRED - files)}")
    stage = scratch / "source"
    for name in sorted(files):
        check_name(name)
        original = ROOT / name
        if original.resolve() != original:
            raise RuntimeError(f"Unexpected source symlink: {name}")
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, dest)
    for name in (".gitignore", ".moonignore"):
        shutil.copyfile(ROOT / name, stage / name)
    # Check exclusions even on CI where no local notes or caches exist.
    for rel in ("reviews/SIMULATED-USER-FEEDBACK-probe.md", "work/probe.txt",
                "examples/iana-gate/_build/probe.txt", "scripts/__pycache__/probe.pyc"):
        file = stage / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("must remain outside the distribution\n", encoding="utf-8")
    subprocess.run(["moon", "package"], cwd=stage, check=True)
    archive, = (stage / "_build/publish").glob("*.zip")
    unpacked = scratch / "unpacked"
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        if len(names) != len(set(names)) or set(names) != files:
            raise RuntimeError(f"Archive inventory differs: {sorted(files ^ set(names))[:15]}")
        for name in names:
            if zipped.read(name) != (ROOT / name).read_bytes():
                raise RuntimeError(f"Packaged content changed: {name}")
        zipped.extractall(unpacked)
    print(f"{archive.name}: {len(names)} verified files, SHA-256 {sha256(archive.read_bytes()).hexdigest()}",
          flush=True)
    return unpacked, archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="retain the checked local archive in a new file")
    args = parser.parse_args()
    if args.save and args.save.exists():
        parser.error("Choose an unused output file")
    with tempfile.TemporaryDirectory(prefix="frictionless-dist-") as folder:
        unpacked, archive = build(Path(folder))
        for command in [
            ["moon", "build", "--release", "--target", "native", "examples/indexed-monitor"],
            [sys.executable, "scripts/test_projection_chunks.py"],
            [sys.executable, "scripts/test_head_stream.py"],
            [sys.executable, "scripts/check_clock_exchange.py"],
            [sys.executable, "examples/iana-gate/run.py", "--local", "."],
            ["moon", "build", "--release", "--target", "js", "src/api"],
            [sys.executable, "examples/iris-correction/run.py", "--check"],
            ["node", "scripts/cli.mjs", "validate", "examples/iana-tzdb/datapackage.json"],
        ]:
            subprocess.run(command, cwd=unpacked, check=True)
        if args.save:
            with archive.open("rb") as src, args.save.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    print("Unpacked Native, clock API, MoonFrame and CLI passed.")


if __name__ == "__main__":
    main()
