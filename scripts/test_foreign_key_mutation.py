"""Check that the SQLite oracle catches a compiled implementation dropping tuple components."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from benchmark_foreign_keys import ROOT, fixture, measure

with tempfile.TemporaryDirectory(prefix="foreign-key-mutation-") as tmp:
    scratch = Path(tmp)
    manifest, expected = fixture(scratch, 256)
    measure(ROOT, manifest, expected)
    mutant = scratch / "module"
    shutil.copytree(ROOT / "src", mutant / "src")
    shutil.copytree(ROOT / ".mooncakes", mutant / ".mooncakes")
    for name in ("moon.mod", "package.json"):
        shutil.copyfile(ROOT / name, mutant / name)
    (mutant / "scripts").mkdir()
    shutil.copyfile(ROOT / "scripts/cli.mjs", mutant / "scripts/cli.mjs")
    keys = mutant / "src/core/keys.mbt"
    original = keys.read_text(encoding="utf-8")
    needle = "positions.map(p => {\n    match row[p]"
    if original.count(needle) != 1:
        raise RuntimeError("Update the mutation site for the current key projection")
    keys.write_text(original.replace(needle, "[positions[0]].map(p => {\n    match row[p]"), encoding="utf-8")
    subprocess.run(["moon", "build", "--target", "js", "--release"], cwd=mutant, check=True)
    try:
        measure(mutant, manifest, expected)
    except ValueError as exc:
        if not str(exc).startswith("SQLite expected "):
            raise
        print("Dropped composite-key component detected:", exc)
    else:
        raise AssertionError("The SQLite comparison missed the dropped component")
