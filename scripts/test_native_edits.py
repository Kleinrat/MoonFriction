"""Native MFDI1 structural edits, page reuse, rollback and MFD1 interoperability."""
import argparse
import json
from pathlib import Path
import tempfile

from test_native import digest, encoded_state, execute, put, reference


if not __debug__:
    raise RuntimeError("Run without -O or PYTHONOPTIMIZE")


def exercise(exe, root):
    data = root / "data"
    data.mkdir()
    values = {}
    revision = 9
    cache = root / "index"
    source = root / "source.json"

    def write(name, content):
        path = data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode())
        values[name] = digest(content)
        return [name, values[name]]

    for i in range(256):
        write(f"f{i:03d}", str(i))
    source.write_bytes(encoded_state(values, revision))
    token = reference(values, revision)[1]

    def run(operation, *args, index=cache, status=0):
        return execute([exe, "shards", operation, data, index, *args], status, native=True)

    run("index", "--expect", token, "--out", cache, index=source)

    def edit(*, index=cache, status=0, **changes):
        plan = dict(base=token, add=[], remove=[], rename=[], files=[])
        plan.update(changes)
        return run("edit-index", "--trusted-changes", put(root / "plan", plan),
                   index=index, status=status)

    def reject(**changes):
        before = cache.read_bytes()
        edit(status=2, **changes)
        assert before == cache.read_bytes()

    rounds = []

    def accept(paths, updates, **changes):
        nonlocal revision, token
        out = edit(**changes)
        revision += 1
        content, token = reference(values, revision)
        assert out["action"] == "edit-index" and out["coverage"] == "selected"
        assert (out["checkedFiles"], out["changedFiles"]) == (paths, updates)
        assert (out["root"], out["receipt"], out["revision"]) == (content, token, revision)
        assert out["count"] == len(values)
        assert out["index"]["committedBytes"] == cache.stat().st_size
        wire = encoded_state(values, revision)
        assert out["index"]["portableBytes"] == len(wire)
        target = root / f"output-{revision}.json"
        run("export-index", "--expect", token, "--out", target)
        assert target.read_bytes() == wire
        check = run("verify-index", "--expect", token)
        assert check["coverage"] == "full" and check["checkedFiles"] == len(values)
        rounds.append(dict(count=len(values), writes=out["index"]["pagesWritten"]))
        return out["index"]["pagesWritten"]

    sample = ["f000", values["f000"]]
    reject()
    reject(base="0" * 64, files=[sample])
    reject(unexpected=[], files=[sample])
    reject(remove=["missing"])
    reject(remove=["f000"])
    reject(files=[sample], remove=["f000"])
    reject(add=[sample])
    reject(rename=[["f001", "f001"]])
    reject(remove=["../file"])
    reject(add=[["f001", "0" * 64]])
    no_op = edit(files=[sample])
    assert no_op["revision"] == revision and no_op["index"]["bytesWritten"] == 0

    # Crossing 16^2 lets the old root become a complete child. Simulate
    # interruption before the header write and during its checksum write.
    old, before = token, cache.read_bytes()
    tail = write("末", "new")
    reject(add=[tail, tail])
    reject(add=[["末", "a" * 64]])
    written = accept(1, 1, add=[tail])
    assert written == 3
    after = cache.read_bytes()
    assert after[8192:len(before)] == before[8192:]
    interrupted = root / "interrupted"
    corrupt = bytearray(after)
    corrupt[4096] ^= 1
    for cut in [before + after[len(before):-7], corrupt]:
        interrupted.write_bytes(cut)
        run("verify-index", "--expect", token, index=interrupted, status=2)
        restored = root / "restored.json"
        run("export-index", "--expect", old, "--out", restored, index=interrupted)
        assert restored.read_bytes() == source.read_bytes()
        restored.unlink()
        replay = edit(index=interrupted, base=old, add=[tail])
        assert replay["receipt"] == token
        assert interrupted.read_bytes() == after
    interrupted.write_bytes(after[:-1])
    for expected in [old, token]:
        run("verify-index", "--expect", expected, index=interrupted, status=2)

    (data / "末").unlink()
    del values["末"]
    written = accept(0, 1, remove=["末"])
    assert written == 1
    assert reference(values, revision)[1] != old

    # Mixed edits cross rank boundaries, with both a rename and a removal.
    (data / "f016").unlink()
    del values["f016"]
    (data / "f030").unlink()
    del values["f030"]
    rename = [["f030", "a/🚊"]]
    write("a/🚊", "wrong")
    reject(rename=rename)
    write("a/🚊", "30")
    changed = write("f254", "edited")
    added = write("f031a", "added")
    written = accept(4, 4, files=[changed, sample], add=[added],
                     remove=["f016"], rename=rename)
    assert written == 4
    proof = run("prove-index", "--expect", token, "--path", "a/🚊")
    execute([exe, "shards", "check-proof", data / "a/🚊", put(root / "proof", proof),
             "--expect", token, "--path", "a/🚊"], 0, native=True)
    return rounds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="mf-edit-") as folder:
        print(json.dumps(exercise(parser.parse_args().binary.resolve(), Path(folder))))
