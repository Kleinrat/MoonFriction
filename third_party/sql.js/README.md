# Browser SQLite build

MoonFriction uses the sql.js 1.13.0 wrapper and SQLite 3.49.1 in the two
browser replays. The upstream [Makefile](https://github.com/sql-js/sql.js/blob/v1.13.0/Makefile)
also links `extension-functions.o` from a historical [contribution](https://www.sqlite.org/contrib/).
Its separate redistribution terms could not be verified. This build does
not download, compile or link that contribution. Its wrapper binding, the
two registration calls and the export have been removed. Do not substitute
the precompiled npm distribution.

## Reproduce from the repository root

Use Python 3.9+ with Emscripten 4.0.5
([emsdk](https://github.com/emscripten-core/emsdk/releases/tag/4.0.5),
toolchain build `d7f8ff5e2ca3539c33fae81e98f7c56ef9fa1239`). The recorded
build ran on macOS arm64. Use an empty output directory name for each build.

```sh
# With emsdk 4.0.5 checked out at $EMSDK_PATH
"$EMSDK_PATH/emsdk" install 4.0.5
"$EMSDK_PATH/emsdk" activate 4.0.5
. "$EMSDK_PATH/emsdk_env.sh"
mkdir -p work
curl -fLsS https://codeload.github.com/sql-js/sql.js/tar.gz/refs/tags/v1.13.0 -o work/sqljs.tar.gz
curl -fLsS https://sqlite.org/2025/sqlite-amalgamation-3490100.zip -o work/sqlite.zip
python3 scripts/rebuild_browser_sqlite.py work/sqljs.tar.gz work/sqlite.zip work/repro
for file in sql-wasm.js sql-wasm.wasm LICENSE AUTHORS; do
  cmp "work/repro/$file" "third_party/sql.js/$file" || exit 1
done
node tests/browser/sqlite.mjs
```

The script verifies the sql.js tarball (SHA-256
`a78efa0923b22911eaec3e478253a51495dc2ddd2e74af0b7ac0297c367f0064`)
and SQLite amalgamation (SHA3-256
`e7eb4cfb2d95626e782cfa748f534c74482f2c3c93f13ee828b9187ce05b2da7`).
It extracts only the wrapper inputs, license, authors and sqlite3.c.
It prints the two compiler commands, omits Closure minification, and writes
the link map to `work/repro/sqlite.map`. The only application object is
`sqlite3.o`. The map also includes Emscripten system libraries and LTO output.

| File | SHA-256 |
| --- | --- |
| sql-wasm.js | 892364dd08ed4d7be59718f63f53bb261dbc55eef55348c744ead33fe49df21d |
| sql-wasm.wasm | 96c9045ad04e88a6a41c06da5420ea2514787202067e9ba1b1e61108782150b4 |

The browser builds check these hashes. The runtime test checks the queries
used by the replays and absence of legacy functions both after opening and
after exporting a database. The runtime test alone cannot prove which
objects were linked.

## Redistribution

Keep sql.js LICENSE and AUTHORS with the rebuilt files, together with
compiler-rt-LICENSE, the parent directory's emscripten-LICENSE and
musl-COPYRIGHT. The [SQLite core](https://sqlite.org/copyright.html) is
public domain. Emscripten 4.0.5 includes
[dlmalloc](https://github.com/emscripten-core/emscripten/blob/4.0.5/system/lib/dlmalloc.c#L51-L55)
and [compiler-rt](https://github.com/emscripten-core/emscripten/blob/4.0.5/system/lib/compiler-rt/LICENSE.TXT).
