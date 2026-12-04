"""Assemble the self-hosted judge replay beside the existing trial."""
from pathlib import Path
from shutil import copyfile

root = Path(__file__).resolve().parents[1]
source = root / "examples/austria-correction"
target = root / "work/trial/austria"
deps = root / "tests/browser/node_modules"
target.mkdir(parents=True, exist_ok=True)
for name in ("index.html", "page.js", "worker.js", "replay.mjs", "before.csv.gz", "after.csv.gz", "DATA-LICENSE"):
    copyfile(source / name, target / name)
for path, name in [
    (root / "_build/js/release/build/src/api/api.js", "api.js"),
    (deps / "papaparse/papaparse.min.js", "papaparse.min.js"),
    (deps / "papaparse/LICENSE", "PapaParse-LICENSE"),
    (deps / "sql.js/dist/sql-wasm.js", "sql-wasm.js"),
    (deps / "sql.js/dist/sql-wasm.wasm", "sql-wasm.wasm"),
    (deps / "sql.js/LICENSE", "sql.js-LICENSE"),
    (root / "LICENSE", "LICENSE"), (root / "NOTICE.md", "NOTICE.md"),
    (root / "third_party/NyaCSV-APACHE-2.0.txt", "NyaCSV-LICENSE"),
    (root / "third_party/unicode/LICENSE", "Unicode-LICENSE"),
    (root / ".mooncakes/moonbitstack/moonschema/LICENSE", "moonschema-LICENSE"),
    (root / "action/notices/moonbit-core-LICENSE", "moonbit-core-LICENSE"),
    (root / "action/notices/moonbit-core-NOTICE", "moonbit-core-NOTICE"),
]:
    copyfile(path, target / name)
