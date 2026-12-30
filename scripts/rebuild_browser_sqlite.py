"""Reproduce the browser SQL engine in a NEW directory. See third_party/sql.js/README.md."""
import argparse
from hashlib import sha256, sha3_256
from pathlib import Path
import shlex
import subprocess
import tarfile
import zipfile


def require(ok, why):
    if not ok:
        raise ValueError(why)


def build(sqljs, sqlite, out):
    require(sha256(sqljs.read_bytes()).hexdigest() ==
            "a78efa0923b22911eaec3e478253a51495dc2ddd2e74af0b7ac0297c367f0064", "sql.js 1.13.0 source mismatch")
    require(sha3_256(sqlite.read_bytes()).hexdigest() ==
            "e7eb4cfb2d95626e782cfa748f534c74482f2c3c93f13ee828b9187ce05b2da7", "SQLite 3.49.1 mismatch")
    version = subprocess.check_output(["emcc", "--version"], text=True).splitlines()[0]
    print(version)
    require(" 4.0.5 " in version, "Use Emscripten 4.0.5")
    out.mkdir()
    # Do not execute the upstream Makefile or extract any prebuilt distribution.
    with tarfile.open(sqljs, "r:gz") as source:
        for name in ("LICENSE", "AUTHORS", "src/api.js", "src/exported_functions.json",
                     "src/exported_runtime_methods.json", "src/shell-pre.js", "src/shell-post.js"):
            data = source.extractfile("sql.js-1.13.0/" + name).read()
            (out / Path(name).name).write_bytes(data)
    with zipfile.ZipFile(sqlite) as source:
        (out / "sqlite3.c").write_bytes(source.read("sqlite-amalgamation-3490100/sqlite3.c"))

    # Drop the binding, the calls on open/reopen and the export. No stub.
    api = out / "api.js"
    text = api.read_text(encoding="utf-8")
    start = text.index("    var registerExtensionFunctions = cwrap(")
    end = text.index("    var sqlite3_update_hook", start)
    text = text[:start] + text[end:]
    call = "        registerExtensionFunctions(this.db);\n"
    require(text.count(call) == 2, "unexpected open/export wrapper")
    api.write_bytes(text.replace(call, "").encode())
    exports = out / "exported_functions.json"
    exports.write_bytes(exports.read_bytes().replace(b'"_RegisterExtensionFunctions",\n', b''))
    for path in (api, exports):
        require(b"registerextensionfunctions" not in path.read_bytes().lower(), path.name)

    def run(*args):
        print(shlex.join(args), flush=True)
        subprocess.run(args, cwd=out, check=True)

    run("emcc", "-Oz", "-DSQLITE_OMIT_LOAD_EXTENSION", "-DSQLITE_DISABLE_LFS", "-DSQLITE_ENABLE_FTS3",
        "-DSQLITE_ENABLE_FTS3_PARENTHESIS", "-DSQLITE_THREADSAFE=0", "-DSQLITE_ENABLE_NORMALIZE",
        "-c", "sqlite3.c", "-o", "sqlite3.o")
    run("emcc", "-Oz", "-flto", "-sRESERVED_FUNCTION_POINTERS=64", "-sALLOW_TABLE_GROWTH=1",
        "-sEXPORTED_FUNCTIONS=@exported_functions.json", "-sEXPORTED_RUNTIME_METHODS=@exported_runtime_methods.json",
        "-sSINGLE_FILE=0", "-sNODEJS_CATCH_EXIT=0", "-sNODEJS_CATCH_REJECTION=0", "-sSTACK_SIZE=5MB",
        "-sWASM=1", "-sALLOW_MEMORY_GROWTH=1", "sqlite3.o", "-Wl,-Map=sqlite.map",
        "--pre-js", "api.js", "-o", "sql-wasm.js")
    table = (out / "sqlite.map").read_bytes()
    require(b"sqlite3.o" in table and b"extension-functions" not in table
            and b"RegisterExtensionFunctions" not in table, "unexpected linker map")
    (out / "sql-wasm.js").write_bytes(b"".join((out / name).read_bytes() for name in
                                             ("shell-pre.js", "sql-wasm.js", "shell-post.js")))
    for name in ("sql-wasm.js", "sql-wasm.wasm", "LICENSE", "AUTHORS"):
        print(sha256((out / name).read_bytes()).hexdigest(), name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqljs", type=Path)
    parser.add_argument("sqlite", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    build(args.sqljs, args.sqlite, args.out)
