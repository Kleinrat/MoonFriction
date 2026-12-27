"""Exercise the *unpacked* native CLI. An empty PATH excludes node, moon and shell helpers."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import time
import shutil
import subprocess
import tempfile
import zipfile

import test_csv_lineage
import test_csv_trace
import test_csv_versions

ROOT = Path(__file__).resolve().parents[1]
IS_WIN = os.name == "nt"
PROGRAM = "moonfriction.exe" if IS_WIN else "moonfriction"


def execute(args, code, *, native=False, cwd=None):
    env = {**os.environ, "PATH": ""} if native else os.environ
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=90)
    assert result.returncode == code, (args[:8], code, result.returncode, result.stdout[:500], result.stderr[:500])
    if code == 2:
        assert not result.stdout, result.stdout[:500]
        data = json.loads(result.stderr)
        assert not data["ok"]
        if not native and Path(args[1]).name == "shard-integrity.mjs":
            assert data["error"]
        else:
            assert data["complete"] is False and data["message"]
    else:
        data = json.loads(result.stdout)
        assert data["ok"] is (code == 0)
    return data


def put(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_bytes())


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def reference(entries, revision):
    paths = sorted(entries, key=str.encode)
    leaves = [digest("mfd1/leaf/" + entries[path] + "/" + path) for path in paths]
    level = 0
    while True:
        level += 1
        leaves = [digest(f"mfd1/node/{level}/{i // 16}/" + "".join(leaves[i:i+16]))
                  for i in range(0, len(leaves), 16)]
        if len(leaves) == 1:
            return leaves[0], digest(f"mfd1/receipt/{len(paths)}/{revision}/{leaves[0]}")


def encoded_state(values, revision):
    rows = sorted(values.items(), key=lambda pair: pair[0].encode())
    data = dict(format="MFD1-json-v1", revision=revision, files=rows)
    return (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def csv_checks(exe, home, tmp):
    cli = ROOT / "scripts/cli.mjs"
    calls = 0

    def compare(args, code):
        nonlocal calls
        actual = execute([exe, "csv", *args], code, native=True, cwd=home)
        expected = execute(["node", cli, "csv", *args], code, cwd=home)
        assert actual == expected, (args[:6], str(actual)[:800], str(expected)[:800])
        calls += 1
        return actual["report"]

    def bad(*args):
        return execute([exe, "csv", *args], 2, native=True, cwd=home)

    base = "examples/csv-versions/"
    files = [base + f"{phase}-{table}.csv" for table in ("products", "orders") for phase in ("old", "new")]
    changes = compare(["diff", *files[:2], "--key", "sku"], 0)
    assert [r["key"] for r in changes["removed"]] == [["001"]]
    assert changes["changed"][0]["new_lines"] == [2, 3]
    impact = compare(["impact", *files, "--parent-key", "sku", "--child-key", "order_id", "--ref", "product"], 1)
    assert {r["key"][0]: r["reason"] for r in impact["findings"]} == {
        "A": "target_removed", "B": "reference_changed", "D": "source_added"}
    folder = "examples/pair-audit/"
    for name, code in (("prior", 1), ("fixed", 0)):
        event = compare(["events", folder + name + ".csv", folder + "goals.csv", folder + "goalscorers.json"], code)
        assert event["event_rows"] == 5 and event["groups"][0]["observed"] == [5, 0]
    for action, oracle in (("lineage", test_csv_lineage.oracle), ("trace", test_csv_trace.oracle)):
        plan = f"examples/csv-{action}/plan.json"
        report = compare([action, plan], 1)
        oracle(home / plan, report)
        if action == "lineage":
            assert len(report["cells"]) == 7
        else:
            assert report["roots"][0]["root"]["old_lines"] == [2, 3]
        assert max(a["hops"] for r in report["roots"] for a in r["affected"]) == 3
        target = tmp / action
        shutil.copytree((home / plan).parent, target)
        duplicate = target / "bad.json"
        duplicate.write_bytes(b'{"tables": [],"\\u0074ables": [], "relationships":[]}')
        bad(action, duplicate)
        for text in ['{"a":"\\ud800"}', '['*65 + '0' + ']'*65, 'null', '{']:
            duplicate.write_text(text, encoding="utf-8")
            bad(action, duplicate)
        data = read(home / plan)
        sample = data["tables"][0]["before"]
        data["tables"][0]["before"] = ".//" + sample
        regular = put(target / "compat.json", data)
        oracle(regular, compare([action, regular], 1))
        for name in ("../outside.csv", "/root.csv", "https://example.com/t", "A:\\file", "a/../b"):
            data["tables"][0]["before"] = name
            bad(action, put(duplicate, data))
        data["tables"][0]["before"] = sample
        data["relationships"].append(data["relationships"][0])
        bad(action, put(duplicate, data))
    # Generate independently keyed pairs, including significant leading zeros.
    rng = random.Random(446)
    a, b = tmp / "上期.csv", tmp / "本期.csv"
    def write(path, entries):
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            w = csv.writer(stream)
            w.writerow(["城市", "编号", "名称"])
            rows = list(entries.items())
            rng.shuffle(rows)
            for key, text in rows:
                w.writerow([*key, text])

    def delta():
        return ["diff", a, b, "--key", "城市", "--key", "编号"]
    pool = ["西湖", 'a,"b"\r\n🎒', "", "001", "a\nb", "试验𠮷", "🐕", "z\r💡", "  "]
    for size in (0, 1, 17, 257, 1001):
        old = {("城" + str(i % 5), str(i).zfill(4)): rng.choice(pool) for i in range(size)}
        new = {k: (v if rng.randrange(2) else rng.choice(pool)) for k, v in old.items() if rng.randrange(5)}
        new[("城0", "0")] = "新\r\n名称"
        write(a, old)
        write(b, new)
        report = compare(delta(), 0)
        # Read physical CSV with the stdlib before comparing logical values.
        def records(file):
            with file.open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.reader(stream)
                next(rows)
                return {(city, code): text for city, code, text in rows}
        first, last = records(a), records(b)
        assert {tuple(x["key"]) for x in report["added"]} == last.keys() - first.keys()
        assert {tuple(x["key"]) for x in report["removed"]} == first.keys() - last.keys()
        assert {tuple(x["key"]) for x in report["changed"]} == {
            k for k in first.keys() & last.keys() if first[k] != last[k]}
    write(a, {("a", "1"): "v"})
    write(b, {("a", "1"): "v"})
    with b.open("ab") as out:
        out.write(b"a,1,dup\n")
    assert compare(delta(), 1)["conflicts"]
    for data in (b"", b"\xff\xff", b'a,b\n"x\n', b"x,y\n1,2,3\n",
                 b"x,y\n" + b"," * 4096, b"x,y\n1," + b"a" * 16777216):
        b.write_bytes(data)
        bad("diff", b, b, "--key", "x")
    bad("diff", *files[:2], "--key", "sku", "--key", "sku")
    bad("diff", *files[:2], "--key", "sku", "--extra")
    bad("lineage", tmp / "absent.json")
    return calls


def graph_regressions(exe, tmp):
    def trace(cli, path, code):
        output = execute([exe, "csv", "trace", path], code, native=True)
        return output if code == 2 else output["report"]

    def lineage(cli, path, code):
        output = execute([exe, "csv", "lineage", path], code, native=True)
        return output["message"] if code == 2 else output["report"]

    def versions(cli, operation, *args, status=0):
        payload = execute([exe, "csv", operation, *args], status, native=True)
        return payload if status == 2 else payload["report"]

    return {"versions": test_csv_versions.replay(exe, tmp, run=versions),
            "trace": test_csv_trace.replay(exe, tmp / "trace-contract", run=trace),
            "lineage": test_csv_lineage.replay(exe, tmp / "field-contract", run=lineage)}


def shard_checks(exe, tmp):
    def host(*args, code=0):
        return execute([exe, "shards", *args], code, native=True, cwd=tmp)

    def node(*args, code=0):
        return execute(["node", ROOT / "scripts/shard-integrity.mjs", *args], code, cwd=tmp)

    inventory = tmp / "交付"
    inventory.mkdir()
    state, sqlite, updated = tmp / "base.json", tmp / "compare.db", tmp / "updated.json"
    changes = tmp / "changes.json"
    host("build", inventory, state, code=2)
    assert not state.exists()
    (inventory / "a.csv").write_bytes(b"X")
    singleton = host("build", inventory, tmp / "singleton.json")
    assert singleton["receipt"] == "d2b1585dcf5b933ce6121cdee89a3720b4584b72f2e51dc879ea697531b41945"
    names = ["a.csv", "💡", "\ue010-longer", "分片/样本.bin", "0", ".note"]
    names += ["group%02d/%04d" % (n % 5, n) for n in range(251)]
    values = {}
    for n, name in enumerate(names):
        path = inventory / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(bytes(range(256)) * 1025 if n == 3 else bytes([n % 256]) * n)
        values[name] = digest(path.read_bytes())
    expected, receipt = reference(values, 1)
    base = host("build", inventory, state)
    other = node("build", inventory, sqlite)
    assert base["receipt"] == other["receipt"] == receipt and base["root"] == expected
    assert base["checkedBytes"] == other["checkedBytes"] == sum((inventory / k).stat().st_size for k in names)
    assert base["checkedFiles"] == len(values) == 257
    original = state.read_bytes()
    assert original == encoded_state(values, 1)
    host("build", inventory, state, code=2)
    host("build", inventory, inventory / "child.json", code=2)
    assert not (inventory / "child.json").exists() and state.read_bytes() == original
    host("verify", inventory, state, "--expect", receipt)
    host("verify", inventory, state, "--expect", "0"*64, code=2)
    for kind in ("digest", "revision", "order", "duplicate", "unknown"):
        data = read(state)
        if kind == "digest":
            data["files"][0][1] = "1"*64
        elif kind == "revision":
            data["revision"] += 1
        elif kind == "order":
            data["files"].reverse()
        elif kind == "duplicate":
            data["files"].append(data["files"][0])
        else:
            data["extra"] = True
        host("verify", inventory, put(tmp / "tampered", data), "--expect", receipt, code=2)
    approved = []
    for name in ("a.csv", "💡", names[8]):
        data = ("replacement:" + name).encode()
        approved.append([name, digest(data)])
        (inventory / name).write_bytes(data)
        values[name] = digest(data)
    plan = {"base": receipt, "files": approved}
    def update(output, change, *, code=0, source=state):
        return host("update", inventory, source, "--trusted-changes", put(changes, change), "--out", output, code=code)
    for bad in ([], [approved[0]]*2, approved + [["unknown", "a"*64]],
                approved + [["../bad", "b"*64]], [approved[0], ["💡", "a"*64]]):
        update(updated, {"base": receipt, "files": bad}, code=2)
        assert state.read_bytes() == original and not updated.exists()
    update(updated, dict(plan, base="b"*64), code=2)
    update(state, plan, code=2)
    assert state.read_bytes() == original
    # An unreported edit is outside the selected coverage and must show up on full verification.
    missed = inventory / names[9]
    before = missed.stat()
    old = missed.read_bytes()
    missed.write_bytes(b"X" * len(old))
    os.utime(missed, ns=(before.st_atime_ns, before.st_mtime_ns))
    revised = update(updated, plan)
    peer = node("update", inventory, sqlite, "--trusted-changes", changes)
    root, token = reference(values, 2)
    assert updated.read_bytes() == encoded_state(values, 2)
    assert revised["coverage"] == "selected" and revised["checkedFiles"] == revised["changedFiles"] == 3
    assert revised["receipt"] == peer["receipt"] == token and revised["root"] == root
    assert revised["revision"] == 2 and state.read_bytes() == original
    def selected(names, code):
        return host("verify", inventory, updated, "--expect", token, "--paths",
                    put(tmp / "selection.json", names), code=code)
    subset = selected(["a.csv", "分片/样本.bin"], 0)
    assert subset["checkedFiles"] == 2 and subset["count"] == 257 and subset["coverage"] == "selected"
    assert selected([names[9]], 1)["errors"] == 1
    for bad in ([], ["a.csv"]*2, ["unknown"], [None], ["../traversal"]):
        selected(bad, 2)
    failure = host("verify", inventory, updated, "--expect", token, code=1)
    assert failure["mismatches"] == [{"path": names[9], "reason": "checksum"}]
    missed.write_bytes(old)
    host("verify", inventory, updated, "--expect", token)
    update(tmp / "stale", plan, source=updated, code=2)
    noop = update(tmp / "copy", dict(plan, base=token), source=updated)
    assert noop["branches"] == 0 and noop["receipt"] == token and noop["revision"] == 2
    proof = tmp / "proof.json"
    for name in ("a.csv", "分片/样本.bin", "💡"):
        args = ["--expect", token, "--path", name]
        got = host("prove", inventory, updated, *args)
        peer = node("prove", inventory, sqlite, *args)
        assert got["proof"] == peer["proof"]
        physical = inventory / name
        node("check-proof", physical, put(proof, got), *args)
        host("check-proof", physical, put(proof, peer), *args)
        text = json.dumps(peer, ensure_ascii=False)
        index = str(peer["proof"]["index"])
        bad = text.replace('"index": ' + index, '"index": ' + index + '.000000000000000000001')
        assert bad != text
        proof.write_text(bad, encoding="utf-8")
        for invoke in (host, node):
            invoke("check-proof", physical, proof, *args, code=2)
        peer["proof"]["index"] = 260
        host("check-proof", physical, put(proof, peer), *args, code=2)
        host("check-proof", physical, put(proof, got), "--expect", receipt, "--path", name, code=2)
        host("check-proof", physical, proof, "--expect", token, "--path", "other", code=2)
    (inventory / "a.csv").unlink()
    # Put a private-use character on the 32-entry boundary. UTF-16 code
    # units would place the supplementary characters before it.
    extras = []
    mixed = ["a", "aa", "杭州", "\ue001-report", "🪂", "𠮷", "𠮷-1", "𠮷-2"]
    for additions in (mixed, [f"new-{i:02d}" for i in range(27)]):
        for filename in reversed(additions):
            (inventory / filename).write_bytes(b"extra")
        extras.extend(additions)
        mismatch = host("verify", inventory, updated, "--expect", token, code=1)
        peer = node("verify", inventory, sqlite, "--expect", token, code=1)
        expected = [{"path": "a.csv", "reason": "missing"}]
        expected.extend({"path": x, "reason": "unexpected"} for x in sorted(extras, key=str.encode))
        assert mismatch["errors"] == peer["errors"] == len(expected)
        assert mismatch["mismatches"] == peer["mismatches"] == expected[:32]
    links = tmp / "links"
    links.mkdir()
    os.link(state, links / "linked")
    host("build", links, tmp / "hard", code=2)
    (links / "linked").unlink()
    try:
        (links / "linked").symlink_to(state)
    except OSError:
        if not IS_WIN:
            raise
        symlink = "requires privilege"
    else:
        host("build", links, tmp / "sym", code=2)
        symlink = "rejected"
    if not IS_WIN:
        os.mkfifo(tmp / "pipe")
        host("verify", inventory, tmp / "pipe", "--expect", token, code=2)
    # Race two writers. A finished snapshot is immutable. The loser must not
    # truncate, replace or append to the new revision.
    (inventory / "a.csv").write_bytes(b"replacement:a.csv")
    race = tmp / "race.json"
    argv = [exe, "shards", "update", inventory, state, "--trusted-changes",
            put(changes, plan), "--out", race]
    env = {**os.environ, "PATH": ""}
    writers = [subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
    reports = [(p.communicate(timeout=60), p.returncode) for p in writers]
    assert sorted(code for _, code in reports) == [0, 2], reports
    assert race.read_bytes() == updated.read_bytes() and state.read_bytes() == original
    assert not list(tmp.glob(".mfd-*"))
    # Interrupt a delivery with a large changed file. The previous snapshot
    # remains readable; a rerun may only create a *new* destination.
    large = inventory / "a.csv"
    block = bytes(range(256)) * 4096
    checksum = hashlib.sha256()
    with large.open("wb") as sink:
        for _ in range(24):
            sink.write(block)
            checksum.update(block)
    target = tmp / "interrupted.json"
    next_edit = {"base": token, "files": [["a.csv", checksum.hexdigest()]]}
    task = [exe, "shards", "update", inventory, updated, "--trusted-changes",
            put(changes, next_edit), "--out", target]
    previous = updated.read_bytes()
    p = subprocess.Popen(task, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(0.01)
    if p.poll() is None:
        p.kill()
    streams = p.communicate(timeout=60)
    assert p.returncode != 0 and not target.exists() and updated.read_bytes() == previous, (p.returncode, streams)
    retry = execute(task, 0, native=True)
    values["a.csv"] = checksum.hexdigest()
    assert retry["checkedBytes"] == 24*1024*1024 and retry["receipt"] == reference(values, 3)[1]
    return {"files": len(values), "updated": len(approved), "branches": revised["branches"],
            "root": root, "receipt": token, "utf8_mismatch_windows": [9, 36], "omitted_detected": True, "exclusive_write": True, "interrupted_retry": True, "symlink": symlink}


def separator_filename(exe, tmp):
    """A legal three-character filename can look exactly like a pair separator."""
    # 819 eight-byte names plus JSON punctuation and 64 hex digits. Adjust
    # the first length so the next name opens at exactly 64 KiB.
    names = [f"{i:08d}" for i in range(819)]
    name = "],["
    content = digest("abc")
    files = {key: content for key in names}
    marker = b'"files":['
    head = encoded_state(files, 1).split(marker)[1][:-3]
    names[0] += "x" * (65536 - len(head) - 2)
    files = {key: content for key in [*names, name, "z"]}
    data = tmp / "separators"
    data.mkdir()
    # Selection only reads this one file, while the receipt covers all rows.
    (data / name).write_bytes(b"abc")
    wire = encoded_state(files, 1)
    assert wire.split(marker)[1][65536:65541] == b'"],["'
    receipt = reference(files, 1)[1]
    state = tmp / "punctuation.json"
    select = put(tmp / "pick-punctuation.json", [name])
    verify = [exe, "shards", "verify", data, state, "--expect", receipt, "--paths", select]
    for raw in (wire, wire.replace(marker, marker + b" " * 65536, 1),
                json.dumps(json.loads(wire), sort_keys=True).encode(),
                wire.replace(b'"],["', b'"] , ["', 1)):
        assert json.loads(raw) == json.loads(wire)
        state.write_bytes(raw)
        result = execute(verify, 0, native=True)
        assert (result["checkedFiles"], result["checkedBytes"], result["receipt"]) == (1, 3, receipt)
    for bad_name in (b"00000000", b"00000818"):
        state.write_bytes(wire.replace(bad_name, b"\xff" + bad_name[1:], 1))
        failure = execute(verify, 2, native=True)
        assert "UTF-8" in failure["message"] and state.name in failure["message"]
    for raw in (wire[:-3] + b",]}\n", wire[:-3] + b",  ]}\n",
                wire[:-3] + b',["z","bad"]]}\n', wire.replace(marker, marker + b",", 1),
                wire.replace(b'"],["', b'"],,["', 1)):
        state.write_bytes(raw)
        execute(verify, 2, native=True)

    # Update only the real file. An escaped first key forces the JSON reader
    # across the false separator, then the compact output exercises readback.
    mixed = wire.replace(b'["00000000', br'["\u00300000000', 1)
    assert json.loads(mixed) == json.loads(wire)
    state.write_bytes(mixed)
    (data / name).write_bytes(b"edit")
    files[name] = digest("edit")
    plan = put(tmp / "edit.json", {"base": receipt, "files": [[name, files[name]]]})
    target = tmp / "revised.json"
    result = execute([exe, "shards", "update", data, state, "--trusted-changes", plan,
                      "--out", target], 0, native=True)
    root, token = reference(files, 2)
    assert (result["checkedFiles"], result["checkedBytes"], result["changedFiles"]) == (1, 4, 1)
    assert (result["revision"], result["root"], result["receipt"]) == (2, root, token)
    assert state.read_bytes() == mixed and target.read_bytes() == encoded_state(files, 2)
    check = [exe, "shards", "verify", data, target, "--expect"]
    execute([*check, receipt, "--paths", select], 2, native=True)
    assert execute([*check, token, "--paths", select], 0, native=True)["checkedBytes"] == 4
    return dict(entries=len(files), revision=result["revision"], changed=result["changedFiles"], receipt=token)


def chunk_boundaries(exe, tmp):
    punctuation = separator_filename(exe, tmp)
    # Force many output batches, including one UTF-8 name that must be JSON-escaped.
    folder = tmp / "mixed"
    folder.mkdir()
    state = tmp / "mixed.json"
    lengths = [0, 1, 1015, 1016, 1017, 4095, 4096, 4097, 16383, 16384, 16385, 32767,
               32768, 32769, 65535, 65536, 65537, 131071, 131072, 131073, 2097153]
    values = {}
    for i in range(1025):
        suffix = '💡-' if IS_WIN else '💡"-'
        name = f"leaf{i:04d}-{suffix}含空格 数据.csv"
        if i == 0 and not IS_WIN:
            name += '"],['  # a delimiter lookalike following an escaped quote
        length = lengths[i] if i < len(lengths) else i % 17
        block = bytes(range(256))
        data = (block * (length//256 + 1))[:length]
        (folder / name).write_bytes(data)
        values[name] = digest(data)
    expected, receipt = reference(values, 1)
    report = execute([exe, "shards", "build", folder, state], 0, native=True)
    assert report["receipt"] == receipt and report["root"] == expected
    assert state.read_bytes() == encoded_state(values, 1) and state.stat().st_size > 3*32768
    check = execute([exe, "shards", "verify", folder, state, "--expect", receipt], 0, native=True)
    assert check["checkedFiles"] == len(values) and check["checkedBytes"] == sum(p.stat().st_size for p in folder.iterdir())
    assert not list(tmp.glob(".mfd-*"))
    names = sorted(values, key=str.encode)
    # Exercise both the large-state reader and the general strict JSON path.
    # Whitespace puts the first name at the batch boundary on all systems.
    wire = state.read_bytes()
    assert len(wire) > 65536
    marker = b',"files":['
    varied = tmp / "varied.json"
    pick = put(tmp / "first.json", [names[0]])
    verify = [exe, "shards", "verify", folder, varied, "--expect", receipt, "--paths", pick]
    for data in (wire.replace(marker, marker + b" "*65536, 1),
                 wire.replace(b'"revision":1', b'"revision":1e0', 1),
                 json.dumps(read(state), sort_keys=True).encode()):
        varied.write_bytes(data)
        assert execute(verify, 0, native=True)["checkedFiles"] == 1
    split = wire.index(b'"],["', wire.index(marker) + len(marker) + 65536) + 2
    for bad in (wire[:split] + b"," + wire[split:],
                wire[:split+1] + b"\xff" + wire[split+1:],
                wire.replace(b'"revision":1', b'"revision":1.0000000000000000001', 1),
                wire.replace(marker, br',"\u0072evision":1,"files":[', 1),
                wire[:-3] + b'],"extra":1}\n', wire + b'{}'):
        varied.write_bytes(bad)
        execute(verify, 2, native=True)
    assert state.read_bytes() == wire
    selected = [names[1019], names[0], names[24]]
    for name in selected:
        (folder / name).write_bytes(b"modified")
    command = [exe, "shards", "verify", folder, state, "--expect", receipt]
    partial = execute([*command, "--paths", put(tmp / "pick.json", selected)], 1, native=True)
    assert partial["mismatches"] == [{"path": x, "reason": "checksum"} for x in selected]
    missing = [names[1], names[1024]]
    for name in missing:
        (folder / name).unlink()
    extras = [f"extra-{i:03d}-新" for i in reversed(range(70))]
    for name in extras:
        (folder / name).write_bytes(b"unlisted")
    mismatch = execute(command, 1, native=True)
    errors = [{"path": x, "reason": "missing" if x in missing else "checksum"}
              for x in sorted(missing + selected, key=str.encode)]
    errors.extend({"path": x, "reason": "unexpected"} for x in sorted(extras, key=str.encode))
    assert mismatch["errors"] == len(errors) and mismatch["mismatches"] == errors[:32]
    assert mismatch["checkedFiles"] == len(values) - len(missing)
    empty = tmp / "empty-delivery"
    empty.mkdir()
    absent = execute([exe, "shards", "verify", empty, state, "--expect", receipt], 1, native=True)
    assert absent["checkedBytes"] == absent["checkedFiles"] == 0 and absent["errors"] == len(values)
    assert absent["mismatches"] == [{"path": x, "reason": "missing"} for x in names[:32]]
    return dict(files=len(values), bytes=state.stat().st_size, boundaries=lengths, punctuation=punctuation)


def airport_records(exe, home):
    sample = home / "examples" / "holdout" / "delivery"
    frozen = read(sample / "extracts.json")
    paths = [sample / (k + "-runways.csv") for k in ("before", "after")]
    assert all(digest(path.read_bytes()) == frozen[path.name] for path in paths)
    result = execute([exe, "csv", "diff", *paths, "--key", "id"], 0, native=True)
    assert result["complete"]
    rows = result["report"]["changed"]
    item = next(r for r in rows if r["key"] == ["308751"])
    assert item["old_lines"] == item["new_lines"] == [2, 2]
    assert frozen["runways_lines"][item["old_lines"][0]-2] == 32530
    assert dict(field="le_heading_degT", before="57", after="43") in item["fields"]
    assert len(rows) == 7 and sum(len(row["fields"]) for row in rows) == 21
    return dict(records=len(rows), changed_cells=21, source_line=32530)


def check_shop_replay(shop, folder):
    stages = shop["stages"]
    original, unapproved, approved, restored = stages
    assert [stage["phase"] for stage in stages] == [
        "original", "unapproved", "approved", "restored"
    ]
    # Derive the expected receipts from the inputs, independent of both the
    # incremental index and the native inventory rebuild.
    files = {name: (folder / name).read_bytes()
             for name in ("datapackage.json", "orders.csv", "products.csv")}
    entries = {name: digest(data) for name, data in files.items()}
    changed = files["orders.csv"].replace(b"102,2,1", b"102,999,1")
    edited = {**entries, "orders.csv": digest(changed)}
    expected = {1: reference(entries, 1), 2: reference(edited, 2), 3: reference(entries, 3)}
    total = sum(map(len, files.values()))
    changed_total = total + len(changed) - len(files["orders.csv"])

    def verify(report, revision, size, ok):
        assert report["action"] == "verify-index" and report["ok"] is ok
        assert report["coverage"] == "full" and report["checkedFiles"] == 3
        assert report["checkedBytes"] == size and report["revision"] == revision
        assert (report["root"], report["receipt"]) == expected[revision]
        if not ok:
            assert report["errors"] == 1
            assert report["mismatches"] == [{"path": "orders.csv", "reason": "checksum"}]

    verify(original["integrity"], 1, total, True)
    verify(unapproved["integrity"], 1, changed_total, False)
    verify(approved["integrity"], 2, changed_total, True)
    verify(restored["previousVerification"], 2, total, False)
    verify(restored["integrity"], 3, total, True)
    for stage, revision in ((approved, 2), (restored, 3)):
        update = stage["update"]
        assert update["ok"] and update["action"] == "update-index"
        assert update["coverage"] == "selected" and update["revision"] == revision
        assert update["changedFiles"] == update["checkedFiles"] == 1
        assert (update["root"], update["receipt"]) == expected[revision]
        assert stage["freshRoot"] == update["root"]

    for stage in stages:
        report = stage["validation"]
        assert report["complete"]
        if stage["phase"] in ("unapproved", "approved"):
            assert report["ok"] is False and report["error_count"] == 1
            fault, = report["errors"]
            assert fault == shop["injected"]
            assert (fault["code"], fault["resource"], fault["field"], fault["row"]) == (
                "foreign-key", "orders", "product_id", 2
            )
            assert fault["source"] == {"path": "orders.csv", "startLine": 3, "endLine": 3}
        else:
            assert report["ok"] and report["error_count"] == 0 and report["errors"] == []
            assert [(r["name"], r["rows"]) for r in report["resources"]] == [
                ("products", 2), ("orders", 2)
            ]

    # Existing fields still describe the first approved update.
    assert shop["original"] == original["validation"]
    assert shop["uncheckedChangeDetected"]
    assert shop["authorizedUpdate"] == approved["update"]
    assert shop["fullVerification"] == approved["integrity"]
    assert shop["freshRoot"] == approved["freshRoot"]


def offline_replay(exe, home, tmp):
    # The archive is read-only input. A successful demonstration must include
    # actual failures and a full read, not just a success flag.
    examples = home / "examples"
    folders = ("shop", "producer", "pair-audit")

    def snapshot():
        return {p.relative_to(examples): digest(p.read_bytes()) for name in folders
                for p in (examples / name).glob("*") if p.is_file()}

    before = snapshot()
    first = execute([exe, "replay"], 0, native=True, cwd=home)
    assert first == execute([exe, "replay", examples], 0, native=True, cwd=tmp)
    assert before == snapshot()
    shop = first["shop"]
    assert first["complete"]
    check_shop_replay(shop, examples / "shop")
    football = first["football"]["incident"]
    assert football["phase"] == "restored"
    assert football["before"]["declared"] == [4, 0]
    assert football["after"]["declared"] == football["after"]["observed"] == [5, 0]
    assert first["stations"]["validation"]["resources"][0]["rows"] == 3
    # Exercise a different valid input. Restoration must preserve the BOM
    # and CRLFs as well as the original quantity.
    sample = tmp / "replay-copy"
    for name in folders:
        shutil.copytree(examples / name, sample / name)
    orders = sample / "shop" / "orders.csv"
    raw = b"\xef\xbb\xbfid,product_id,quantity\r\n101,1,3\r\n102,2,1\r\n"
    orders.write_bytes(raw)
    other = execute([exe, "replay", sample], 0, native=True, cwd=tmp)
    assert orders.read_bytes() == raw
    check_shop_replay(other["shop"], sample / "shop")
    orders.write_bytes(raw.replace(b"101,1,3", b"101,9,3"))
    failure = execute([exe, "replay", sample], 2, native=True, cwd=tmp)
    assert "two valid orders" in failure["message"]
    fault = shop["injected"]
    return dict(phase=football["phase"], checked=shop["fullVerification"]["checkedFiles"],
                injected=fault["code"], source_line=fault["source"]["startLine"],
                football_phase=football["phase"],
                shop_stages=[dict(phase=s["phase"], integrity=s["integrity"]["ok"],
                                  validation=s["validation"]["ok"], revision=s["integrity"]["revision"])
                             for s in shop["stages"]])


def check(exe, home, version):
    assert subprocess.check_output([exe, "--version"], env={**os.environ, "PATH": ""}).decode().strip() == "moonfriction " + version
    assert b"check-proof" in subprocess.check_output([exe, "--help"], env={**os.environ, "PATH": ""})
    with tempfile.TemporaryDirectory(prefix="mf data ") as directory:
        tmp = Path(directory)
        return {"version": version, "binary_sha256": digest(exe.read_bytes()), "replay": offline_replay(exe,home,tmp),
                "compared_csv_reports": csv_checks(exe, home, tmp), "inventory": shard_checks(exe, tmp),
                "batched_state": chunk_boundaries(exe, tmp), "airport_records": airport_records(exe, home),
                **graph_regressions(exe, tmp)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--archive", type=Path)
    target.add_argument("--binary", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="native clean ") as d:
        if options.archive:
            with zipfile.ZipFile(options.archive) as source:
                source.extractall(d)
            home, = Path(d).iterdir()
            binary = home / PROGRAM
            binary.chmod(0o755)
        else:
            home, binary = ROOT, options.binary.resolve()
        result = check(binary, home, options.version)
        text = json.dumps(result, indent=2) + "\n"
        if options.out:
            options.out.write_text(text, encoding="utf-8")
        print(text, end="")
