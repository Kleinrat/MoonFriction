"""File, decoder, chunk and argument boundaries for the two reconcile hosts."""
from itertools import product
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "_build/native/release/build/examples/native-lookup/native-lookup.exe"
JS = ROOT / "scripts/cli.mjs"
CUT = 65536


def test(directory):
    master, detail = directory / "台账.csv", directory / "明细.csv"
    args = ["reconcile", str(master), str(detail), "--key", "id", "ref"]
    count = 0

    def check(status, *opts):
        nonlocal count
        for host in [[str(NATIVE)], ["node", str(JS)]]:
            p = subprocess.run(host + args + list(opts), capture_output=True)
            assert p.returncode == status, (status, p.returncode, p.stderr[:300])
            result = json.loads((p.stdout or p.stderr).decode("utf-8"))
            assert result["complete"] == (status != 2)
            if status == 0:
                assert result["ok"] and result["report"]["matched"] == 1
            if status == 2:
                assert not result["ok"] and "report" not in result
            if host[0] != "node":
                expected = p.stdout
            else:
                assert p.stdout == expected
        count += 1

    # A U+FEFF inside a selected key must survive at any position, even exactly
    # at the start of the next chunk. If either side strips it, the join fails.
    for token, offset, side in product(["é", "中", "😀", "\ufeff"], range(-4, 2), [0, 1]):
        key = token.encode() + b"A"
        for i, file in enumerate([master, detail]):
            prefix = b"note," + [b"id", b"ref"][i] + b"\nx"
            pad = CUT + offset - len(prefix) - 1 if i == side else 0
            file.write_bytes(prefix + b"x" * pad + b"," + key + b"\n")
        check(0)
    master.write_bytes(b"id\nA\n")
    invalid = ["c0", "c1", "c2", "e080", "e0a0", "eda0", "f080", "f09080",
               "f490", "f48f8f", "f5", "ff", "80"]
    prefix = b"ref,note\nA,"
    for token, off in product(invalid, range(-4, 1)):
        detail.write_bytes(prefix + b"x" * (CUT - len(prefix) + off) + bytes.fromhex(token))
        check(2)
    for off in (-1, 0, 1, CUT):
        detail.write_bytes(prefix + b'"q"x' + b"x" * (CUT - len(prefix) - 4 + off) + b"\xff")
        check(2)
    detail.write_bytes(b"ref\nA")
    for limit in ("0", "2147483647", "0" * 40):
        check(0, "--max-examples", limit)
    for limit in ("-1", "2147483648", ""):
        check(2, "--max-examples", limit)
    check(2, "--trim-keys", "--trim-keys")
    check(0, "--format", "json")
    detail.unlink()
    check(2)
    detail.mkdir()
    check(2)
    detail.rmdir()
    with detail.open("wb") as f:
        f.write(prefix)
        f.truncate(16 * 1024 * 1024)
    check(0)
    with detail.open("ab") as f:
        f.write(b"x")
    check(2)
    return count


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(f"{test(Path(tmp))} native and Node input boundary checks passed")
