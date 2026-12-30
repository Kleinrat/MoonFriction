"""Use only the pinned, core-only SQLite rebuild, including in offline pages."""
from hashlib import sha256
from pathlib import Path

SQL = Path(__file__).resolve().parents[1] / "third_party/sql.js"
DIGESTS = {
    "compiler-rt-LICENSE": "1a8f1058753f1ba890de984e48f0242a3a5c29a6a8f2ed9fd813f36985387e8d",
    "sql-wasm.js": "892364dd08ed4d7be59718f63f53bb261dbc55eef55348c744ead33fe49df21d",
    "sql-wasm.wasm": "96c9045ad04e88a6a41c06da5420ea2514787202067e9ba1b1e61108782150b4",
    "LICENSE": "60a3f6e4d7b29b4321359e683b36cf198d24f58e24582070f56e6fa89d5ee2be",
    "AUTHORS": "2bb11c65286bd0f2919022e119671036ff8d85c6cd1522b6ebcc1362e67f2ce5",
}


def check_sqlite(folder=SQL):
    for name, digest in DIGESTS.items():
        if sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name}: expected the pinned sql.js build without legacy extensions")
