"""Exercise the production CLI across crashes, concurrent writers and corrupted snapshots."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CLI = ["node", str(ROOT / "scripts" / "cli.mjs"), "index"]


def run(*args, code=0):
    proc = subprocess.run([*CLI, *map(str, args)], capture_output=True, text=True)
    assert proc.returncode == code, (args, proc.stdout, proc.stderr)
    stream = proc.stdout if proc.stdout.strip() else proc.stderr
    return json.loads(next(line for line in stream.splitlines() if line.startswith("{")))


with tempfile.TemporaryDirectory(prefix="moonfriction-recovery-") as tmp:
    work = Path(tmp)
    shutil.copytree(ROOT / "examples/shop", work / "shop")
    package = work / "shop/datapackage.json"
    products = work / "shop/products.csv"
    products.write_text("id,title\n01,first\n2,second\n")
    snapshot = work / "shop.sqlite"
    initial = run("build", package, snapshot, "products", "id")
    assert initial["revision"] == 1 and initial["stats"]["parsedRows"] == 2
    assert "exist" in run("build", package, snapshot, "products", "id", code=2)["error"].lower()
    run("validate", package, snapshot, "--source", "orders")
    run("validate", package, snapshot, "--source", "unknown", code=2)

    # The preload pauses the actual product update immediately before COMMIT.
    # No fault-injection branch is compiled into the shipped CLI.
    preload = work / "pause.mjs"
    marker = work / "before-commit"
    preload.write_text("""import {DatabaseSync} from 'node:sqlite';
import {writeFileSync} from 'node:fs';
const exec = DatabaseSync.prototype.exec;
DatabaseSync.prototype.exec = function(sql) {
  if (sql === 'COMMIT') {
    writeFileSync(process.env.MOONFRICTION_TEST_MARKER,'ready');
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,30000);
  }
  return exec.call(this,sql);
};
""")
    with products.open("a") as f:
        f.write("3,third\n" * 4000)
    run("validate", package, snapshot, code=2)
    suspended = subprocess.Popen(["node", "--import", preload.as_uri(), *CLI[1:], "update",
                                  str(package), str(snapshot)],
                                 env={**os.environ, "MOONFRICTION_TEST_MARKER": str(marker)})
    try:
        deadline = time.monotonic() + 20
        while not marker.exists() and time.monotonic() < deadline and suspended.poll() is None:
            time.sleep(0.02)
        assert marker.exists(), "update never reached its commit"
    finally:
        suspended.kill()
        suspended.wait()
    if os.name == "nt":
        assert suspended.returncode != 0  # TerminateProcess has no POSIX signal status.
    else:
        assert suspended.returncode == -signal.SIGKILL
    assert run("verify", snapshot)["revision"] == 1
    run("validate", package, snapshot, code=2)

    # Both writers expect revision 1. Only one can publish revision 2.
    args = [*CLI, "update", str(package), str(snapshot), "--expect-revision", "1"]
    writers = [subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    output = [w.communicate(timeout=20) for w in writers]
    assert sorted(w.returncode for w in writers) == [0, 2], output
    winner = next(json.loads(o[0]) for w, o in zip(writers, output) if w.returncode == 0)
    loser = next(o[1] for w, o in zip(writers, output) if w.returncode == 2)
    assert "revision conflict" in loser
    assert winner["revision"] == 2 and winner["stats"]["parsedRows"] == 4000
    assert winner["stats"]["appendedShards"] == winner["stats"]["changedKeys"] == 1
    assert run("update", package, snapshot)["stats"]["parsedRows"] == 0
    run("validate", package, snapshot)

    # Same size and mtime, different bytes. A timestamp-only implementation misses it.
    old_bytes, before = products.read_bytes(), products.stat()
    products.write_bytes(old_bytes.replace(b"third", b"other", 1))
    os.utime(products, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert "stale" in run("validate", package, snapshot, code=2)["error"].lower()
    products.write_bytes(old_bytes)
    with products.open("a") as f:
        f.write('4,"unfinished')
    run("update", package, snapshot, code=2)
    assert run("verify", snapshot)["revision"] == 2
    products.write_bytes(old_bytes)
    run("validate", package, snapshot)

    original_manifest = package.read_text()
    meta = json.loads(original_manifest)
    meta["resources"][0]["schema"]["fields"][1]["constraints"]["minLength"] = 2
    package.write_text(json.dumps(meta))
    for command in ("validate", "update"):
        assert "schema" in run(command, package, snapshot, code=2)["error"].lower()

    package.write_text(original_manifest)
    for sql in ("UPDATE keys SET n=n+1", "UPDATE shards SET rows=rows+1"):
        damaged = work / ("damaged-" + sql.split()[1] + ".sqlite")
        shutil.copyfile(snapshot, damaged)
        with closing(sqlite3.connect(damaged)) as conn, conn:
            conn.execute(sql)
        assert "checksum" in run("verify", damaged, code=2)["error"].lower()
        assert "checksum" in run("validate", package, damaged, "--verify-keys", code=2)["error"].lower()
    print("Crash before COMMIT, competing writers, stale bytes/schema, rollback and corruption checks passed.")
