"""Check the portable JSON cap across a revision-width change without creating 100,000 files."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from test_native import encoded_state, execute, put, reference

CAP = 32 * 1024 * 1024
COUNT = 100000


def inventory(digest, size):
    # A synthetic index. Each path component and the total count fit the portable limits.
    # Multibyte input makes a character-count check observably incorrect.
    prefix = "中文/" + "a"*122 + "/"
    values = {"A": digest}
    for i in range(1, COUNT):
        values[prefix+str(i).zfill(6)] = digest
    width, remainder = divmod(size - len(encoded_state(values, 9)), COUNT-1)
    assert 0 < width < 220
    return {(key if i == 0 else key + "x"*(width + int(i <= remainder))): digest
            for i, key in enumerate(values)}


def run(exe):
    old, new = (sha256(value).hexdigest() for value in (b"a", b"b"))
    summary = []
    with tempfile.TemporaryDirectory(prefix="mf-cap-") as tmp:
        root = Path(tmp)
        data = root / "data"
        data.mkdir()
        # This is a selected update. Only the requested file must be present.
        (data / "A").write_bytes(b"b")
        for extra in (0, 1):
            # 9 -> 10 consumes one extra UTF-8 byte including the same final LF.
            values = inventory(old, CAP-1+extra)
            before = encoded_state(values, 9)
            assert len(before) == CAP-1+extra
            state = root / "base.json"
            state.write_bytes(before)
            plan = put(root / "changes.json", dict(base=reference(values, 9)[1], files=[["A", new]]))
            cache = root / ("cache" + str(extra))
            base = reference(values, 9)[1]
            index = execute([exe, "shards", "index", data, state, "--expect", base,
                             "--out", cache], 0, native=True)
            assert index["index"]["portableBytes"] == len(before)
            target = root / ("out" + str(extra))
            code = 2 if extra else 0
            reply = execute([exe, "shards", "update", data, state, "--trusted-changes", plan,
                             "--out", target], code, native=True)
            change = execute([exe, "shards", "update-index", data, cache, "--trusted-changes", plan],
                             code, native=True)
            if extra:
                assert "32 MiB" in change["message"]
                assert execute([exe, "shards", "export-index", data, cache, "--expect", base,
                                "--out", root/"recovered"], 0, native=True)["receipt"] == base
                assert (root/"recovered").read_bytes() == before
                assert "32 MiB" in reply["message"] and not target.exists()
            else:
                values["A"] = new
                token = reference(values, 10)[1]
                assert reply["coverage"] == "selected" and reply["checkedFiles"] == 1
                assert reply["receipt"] == token == change["receipt"]
                assert change["index"]["portableBytes"] == CAP
                assert execute([exe, "shards", "export-index", data, cache, "--expect", token,
                                "--out", root/"shadow"], 0, native=True)["receipt"] == token
                assert (root/"shadow").read_bytes() == target.read_bytes()
                assert target.stat().st_size == CAP and target.read_bytes() == encoded_state(values, 10)
                result = execute([exe, "shards", "verify", data, target, "--expect", token,
                                  "--paths", put(root / "selection.json", ["A"])], 0, native=True)
                assert result["receipt"] == token and result["coverage"] == "selected"
            assert state.read_bytes() == before and not list(root.glob(".mfd-*"))
            summary.append(dict(expected_bytes=CAP+extra, written=target.exists(), status=code))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    print(json.dumps(run(parser.parse_args().binary.resolve()), indent=2))
