"""Build the replay page without publishing the two historical CSVs."""
from pathlib import Path
import re
from shutil import copyfile

from browser_sqlite import SQL, check_sqlite
from package_docs import markdown

check_sqlite()

root = Path(__file__).resolve().parents[1]
source = root / "examples/austria-correction"
target = root / "work/trial/austria"
deps = root / "tests/browser/node_modules"
target.mkdir(parents=True, exist_ok=True)
for stale in ("before.csv.gz", "after.csv.gz"):
    (target / stale).unlink(missing_ok=True)
if any(target.rglob("*.csv*")):
    raise SystemExit("Keep original CSVs outside the Pages output directory.")
for name in ("index.html", "page.js", "worker.js", "replay.mjs", "DATA-LICENSE"):
    copyfile(source / name, target / name)
files = {
    "NOTICE.md": root / "NOTICE.md",
    "SOFTWARE-NOTICES.md": root / "docs/SOFTWARE-NOTICES.md",
    "DATA-SOURCES.md": root / "docs/DATA-SOURCES.md",
    "DATA-LICENSE": source / "DATA-LICENSE",
}
for path, name in [
    (root / "_build/js/release/build/src/api/api.js", "api.js"),
    (deps / "papaparse/papaparse.min.js", "papaparse.min.js"),
    (deps / "papaparse/LICENSE", "PapaParse-LICENSE"),
    (SQL / "sql-wasm.js", "sql-wasm.js"),
    (SQL / "sql-wasm.wasm", "sql-wasm.wasm"),
    (SQL / "LICENSE", "sql.js-LICENSE"),
    (SQL / "AUTHORS", "sql.js-AUTHORS"),
    (SQL / "compiler-rt-LICENSE", "compiler-rt-LICENSE"),
    (root / "third_party/emscripten-LICENSE", "emscripten-LICENSE"),
    (root / "third_party/musl-COPYRIGHT", "musl-COPYRIGHT"),
    (root / "LICENSE", "LICENSE"),
    (root / "third_party/NyaCSV-APACHE-2.0.txt", "NyaCSV-LICENSE"),
    (root / "third_party/unicode/LICENSE", "Unicode-LICENSE"),
    (root / ".mooncakes/moonbitstack/moonschema/LICENSE", "moonschema-LICENSE"),
    (root / "action/notices/moonbit-core-LICENSE", "moonbit-core-LICENSE"),
    (root / "action/notices/moonbit-core-NOTICE", "moonbit-core-NOTICE"),
]:
    files[name] = path
    copyfile(path, target / name)
version = re.search(r'^version = "([^"]+)"', (root / "moon.mod").read_text(), re.M)[1]
for name in ("NOTICE.md", "SOFTWARE-NOTICES.md", "DATA-SOURCES.md"):
    (target / name).write_bytes(markdown(root, name, files, version).encode("utf-8"))
