"""Black-box restart, damage, contention and interoperability tests for the native MFDI1 cache."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

from test_native import encoded_state, execute, put, read, reference, digest


def replace_header(raw, slot, **fields):
    header = json.loads(raw[slot+64:slot+4096])
    body = json.dumps({**header, **fields}, separators=(",", ":")).encode().ljust(4032, b" ")
    return raw[:slot] + sha256(body).hexdigest().encode() + body + raw[slot+4096:]


def exercise(exe, root, count, revision=1):
    root.mkdir()
    data = root / "data"
    data.mkdir()
    short = ["a", "aa", "b", "ab", "表-1", "公交", "✈", "🚊", "\ue001", "１"]
    if os.name != "nt":
        short += ['a"],["z', 'we"ird', 'Catalog/events:2024.csv']
    names = (short + ["set-%02d/%05d.csv" % (i % 7, i) for i in range(count)])[:count]
    values = {}
    for i, name in enumerate(names):
        p = data / name
        p.parent.mkdir(exist_ok=True)
        raw = str(i).encode()
        p.write_bytes(raw)
        values[name] = digest(raw)
    expected_root, token = reference(values, revision)
    inventory = root / "base.json"
    snapshot = encoded_state(values, revision)
    inventory.write_bytes(snapshot)
    cache = root / "state.index"
    expected = ["--expect", token]

    def do(op, *args, status=0, index=cache):
        return execute([exe, "shards", op, data, index, *args], status, native=True, cwd=root)

    def create(out=cache, status=0):
        return do("index", *expected, "--out", out, index=inventory, status=status)

    def assert_wire(path, expected_entries, version):
        assert path.read_bytes() == encoded_state(expected_entries, version)
        assert read(path)["revision"] == version

    initial = create()
    assert initial["coverage"] == "metadata" and initial["checkedFiles"] == 0
    assert initial["receipt"] == token and initial["root"] == expected_root
    assert initial["index"]["portableBytes"] == len(snapshot)
    assert initial["index"]["committedBytes"] == cache.stat().st_size
    assert do("verify-index", *expected)["checkedFiles"] == count
    create(status=2)
    create(data / "hidden", status=2)
    do("export-index", *expected, "--out", inventory, status=2)
    do("verify-index", "--expect", "0"*64, status=2)
    for paths in [[], ["a", "a"], ["A"], ["../outside"], ["./a"], [None]]:
        do("verify-index", *expected, "--paths", put(root/"bad", paths), status=2)
    check_names = {names[0], names[-1], "🚊" if count > 7 else names[0]}
    if "Catalog/events:2024.csv" in values:
        check_names.add("Catalog/events:2024.csv")
    for name in sorted(check_names):
        fast = do("prove-index", *expected, "--path", name)
        plain = do("prove", *expected, "--path", name, index=inventory)
        assert fast["proof"] == plain["proof"]
        # The existing verifier only receives a proof, a trusted receipt and one file.
        execute([exe,"shards","check-proof",data/name, put(root/"proof",fast),
                 *expected,"--path",name],0,native=True)
        if count == revision == 1:
            for sep in {"/", os.sep}:
                execute([exe, "shards", "check-proof", str(data/name) + sep, root/"proof",
                         *expected, "--path", name], 2, native=True)
    assert_wire(inventory,values,revision)
    original = cache.read_bytes()
    if count == 1 and revision == 1:
        # A self-consistent but defective producer could seal an incorrect
        # size or add unknown fields. A full read recomputes the wire size.
        broken_cache = root / "bad-metadata"
        for fields in (dict(extra=True), dict(json_bytes=1), dict(json_bytes=33554432),
                       dict(json_bytes=len(snapshot)+1)):
            broken_cache.write_bytes(replace_header(original, 0, **fields))
            do("verify-index", *expected, status=2, index=broken_cache)
            do("export-index", *expected, "--out", root/"bad-export", status=2, index=broken_cache)
            assert not (root/"bad-export").exists()
            do("verify-index", *expected, "--paths", put(root/"one", ["a"]), status=2, index=broken_cache)
            do("prove-index", *expected, "--path", "a", status=2, index=broken_cache)
            plan = put(root/"noop", dict(base=token, files=[["a", values["a"]]]))
            do("update-index", "--trusted-changes", plan, status=2, index=broken_cache)
    edits = root / "changes.json"
    same = [["a", values["a"]]]
    for batch in ([], same * 2, [["unknown", "a"*64]], [["a", "B"*64]], [["a", "1"*64]]):
        do("update-index", "--trusted-changes", put(edits, dict(base=token,files=batch)), status=2)
    noop = do("update-index", "--trusted-changes", put(edits,dict(base=token, files=same)))
    assert noop["changedFiles"] == noop["index"]["bytesWritten"] == 0
    assert cache.read_bytes() == original
    if revision == 2147483647:
        (data / "a").write_bytes(b"changed")
        change = put(edits,dict(base=token, files=[["a",digest(b"changed")]]))
        do("update-index", "--trusted-changes", change, status=2)
        assert cache.read_bytes() == original
        return dict(count=count,exhaustion=True)

    rng = random.Random(count)
    keys = sorted(values, key=str.encode)
    last = token
    rounds = []
    for j in range(4):
        selected = list(dict.fromkeys([keys[0], keys[-1], *rng.sample(keys, min(len(keys),6))]))
        changes = []
        for i, name in enumerate(selected):
            raw = ("next %d %d" % (j,i)).encode()
            (data / name).write_bytes(raw)
            values[name] = digest(raw)
            changes.append([name, values[name]])
        put(edits,dict(base=last, files=changes[::-1]))
        revision += 1
        expected_root, new = reference(values,revision)
        standard = do("update", "--trusted-changes", edits, "--out", root/"revised", index=inventory)
        before = cache.read_bytes()
        out = do("update-index","--trusted-changes",edits)
        assert out["changedFiles"] == out["checkedFiles"] == len(selected)
        assert out["receipt"] == standard["receipt"] == new and out["root"] == expected_root
        assert out["index"]["pagesWritten"] == standard["branches"] == out["branches"]
        assert out["coverage"] == "selected"
        assert out["index"]["portableBytes"] == len(encoded_state(values,revision))
        assert out["index"]["committedBytes"] == cache.stat().st_size
        do("update-index","--trusted-changes",edits,status=2)
        do("verify-index","--expect",last,status=2)
        checked = do("verify-index","--expect",new,"--paths",put(root/"paths", selected))
        assert checked["checkedFiles"] == len(selected)
        assert checked["index"]["pagesRead"] == standard["branches"]
        if j == 0:
            # Be explicit about simulated interruption. Keep the old header(s)
            # and range of pages, append partial or complete uncommitted tails.
            after = cache.read_bytes()
            assert after[8192:len(before)] == before[8192:]
            for tail in [after[len(before):-7], after[len(before):]]:
                cut = root/"interrupted"
                cut.write_bytes(before + tail)
                assert do("export-index","--expect",last,"--out",root/"old", index=cut)["receipt"] == last
                assert (root/"old").read_bytes() == inventory.read_bytes()
                (root/"old").unlink()
                do("verify-index","--expect",new,index=cut,status=2)
                assert do("update-index","--trusted-changes",edits,index=cut)["receipt"] == new
                assert cut.read_bytes() == after
            torn = root / "torn"
            ofs = (1 - revision % 2) * 4096
            broken = bytearray(after)
            broken[ofs + 32] ^= 1
            torn.write_bytes(broken)
            do("verify-index","--expect",new,index=torn,status=2)
            assert do("export-index","--expect",last,"--out",root/"recover",index=torn)["receipt"] == last
            assert (root/"recover").read_bytes() == inventory.read_bytes()
            # Valid latest header with damaged payload is not a rollback signal.
            for damaged in [after[:-1], after[:-1]+b"*", b"X"*8192+after[8192:]]:
                torn.write_bytes(damaged)
                do("verify-index","--expect",new,index=torn,status=2)
                do("verify-index","--expect",last,index=torn,status=2)
        if count == 1 and revision == 3:
            # Mix real, intact headers from the compact and append-only files.
            # The older root is either past EOF or after the newer root in a tail.
            fresh = root / "fresh"
            do("index", "--expect", new, "--out", fresh, index=root/"revised")
            compact = fresh.read_bytes()
            after = cache.read_bytes()
            mixed = compact[:4096] + before[4096:8192] + compact[8192:]
            conflict = root / "conflict"
            plan = put(root/"same", dict(base=new, files=changes))
            for raw in (mixed, mixed + before[len(mixed):]):
                conflict.write_bytes(raw)
                for receipt in (new, last):
                    do("verify-index", "--expect", receipt, index=conflict, status=2)
                do("export-index", "--expect", new, "--out", root/"invalid", index=conflict, status=2)
                assert not (root/"invalid").exists()
                do("update-index", "--trusted-changes", plan, index=conflict, status=2)
                assert conflict.read_bytes() == raw
            # A one-byte overlap, an offset into the headers, and invalid sizes
            # must also fail even with a recomputed older header checksum.
            older = json.loads(after[4096+64:8192])
            for fields in (dict(offset=older["offset"]+1), dict(offset=8191),
                           dict(offset=2147483647), dict(length=0), dict(length=-1),
                           dict(length=524289)):
                conflict.write_bytes(replace_header(after, 4096, **fields))
                do("verify-index", "--expect", new, index=conflict, status=2)
            assert do("update-index", "--trusted-changes", plan)["index"]["bytesWritten"] == 0
            assert cache.read_bytes() == after
        shadow = root / ("export-%d"%j)
        assert do("export-index","--expect",new,"--out",shadow)["checkedFiles"] == 0
        assert_wire(shadow,values,revision)
        assert shadow.read_bytes() == (root/"revised").read_bytes()
        (root/"revised").unlink()
        inventory = shadow
        assert do("verify-index","--expect",new)["coverage"] == "full"
        rounds.append(dict(revision=revision,pages=out["branches"],files=len(selected)))
        last = new

    assert (root/"base.json").read_bytes() == snapshot
    compact = root / "compact"
    rebuilt = do("index","--expect",last,"--out",compact,index=inventory)
    assert rebuilt["receipt"] == last and compact.stat().st_size < cache.stat().st_size
    if count > 16:
        # A page outside the selected branch is intentionally not read.
        damaged = bytearray(compact.read_bytes())
        damaged[8192] ^= 1
        scratch = root/"damage"
        scratch.write_bytes(damaged)
        do("verify-index","--expect",last,"--paths",put(root/"tail",[keys[-1]]),index=scratch)
        do("verify-index","--expect",last,"--paths",put(root/"start",[keys[0]]),index=scratch,status=2)
        do("verify-index","--expect",last,index=scratch,status=2)
        do("export-index","--expect",last,"--out",root/"invalid",index=scratch,status=2)
        assert not (root/"invalid").exists()
    (data/"a").write_text("changed after commit", encoding="utf8")
    bad = do("verify-index","--expect",last,"--paths",put(root/"a",["a"]),status=1)
    assert bad["mismatches"] == [dict(path="a",reason="checksum")]
    missing = data/keys[-1]
    missing.unlink()
    (data/"extra").write_text("extra", encoding="utf8")
    assert do("verify-index","--expect",last,status=1)["coverage"] == "full"
    assert not list(root.glob(".mfd-*"))
    return dict(count=count,rounds=rounds,compacted=compact.stat().st_size)


def contend(exe, root):
    folder = root/"data"
    folder.mkdir()
    values = {"update": digest("a")}
    index = root/"shared"
    src = root/"input"
    src.write_bytes(encoded_state(values,1))
    token = reference(values,1)[1]
    execute([exe,"shards","index",folder,src,"--expect",token,"--out",index],0,native=True)
    (folder/"update").write_bytes(b"x" * 4194304)
    values["update"] = sha256((folder/"update").read_bytes()).hexdigest()
    edits = put(root/"change",dict(base=token,files=list(values.items())))
    args = [exe,"shards","update-index",folder,index,"--trusted-changes",edits]
    procs = [subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              env={**os.environ,"PATH":""}) for _ in range(5)]
    outputs = [p.communicate(timeout=60) for p in procs]
    assert sorted(p.returncode for p in procs) == [0,2,2,2,2], outputs
    for p,(stdout,stderr) in zip(procs,outputs):
        if p.returncode:
            message = json.loads(stderr)["message"].lower()
            assert "busy" in message or "stale" in message, message
        else:
            assert json.loads(stdout)["receipt"] == reference(values,2)[1]
    execute([exe,"shards","verify-index",folder,index,"--expect",reference(values,2)[1]],0,native=True)
    return dict(writers=5,commits=1)


def run(exe):
    with tempfile.TemporaryDirectory(prefix="mf-pages-") as work:
        root = Path(work)
        return dict(roundtrips=[exercise(exe,root/str(n),n,9 if n==17 else 1)
                                for n in [1,16,17,257,4097]],
                    exhausted=exercise(exe,root/"end",1,2147483647),contention=contend(exe,root))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",type=Path,required=True)
    print(json.dumps(run(parser.parse_args().binary.resolve()),indent=2,sort_keys=True))
