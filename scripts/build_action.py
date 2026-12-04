"""Build the self-contained JS validator for the GitHub Action, or verify its bytes."""

import argparse
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "_build/js/release/build/action/bridge/bridge.js"
BUNDLED = ROOT / "action/validator.mjs"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare with the committed bundle")
    args = parser.parse_args()
    subprocess.run(["moon", "build", "--release", "--target", "js", "action/bridge"], cwd=ROOT, check=True)
    core = Path(os.environ.get("MOON_CORE_OVERRIDE") or
                Path(os.environ.get("MOON_HOME", Path.home() / ".moon")) / "lib/core")
    files = [(GENERATED, BUNDLED)]
    for name in ["LICENSE", "NOTICE"]:
        files.append((core / name, ROOT / "action/notices" / ("moonbit-core-" + name)))
    for source, dest in files:
        built = source.read_bytes()
        if args.check:
            if not dest.is_file() or dest.read_bytes() != built:
                raise SystemExit(f"{dest.relative_to(ROOT)} differs. Run python3 scripts/build_action.py with the release toolchain and review the change.")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(built)
            print(f"Wrote {dest.relative_to(ROOT)} ({len(built):,} bytes).")
    if args.check:
        print("Action validator and standard library notices match the release build.")


if __name__ == "__main__":
    main()
