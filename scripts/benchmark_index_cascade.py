"""Check ordered evidence against independent SQL and measure the Native process alone."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import tempfile

from benchmark_volume_memory import compare, native
import indexed_monitor as host
from test_delivery_head_compat import encode, seal
from test_native_monitor import oracle


ROOT = Path(__file__).resolve().parents[1]
SOURCES = ["src/core/delivery_store.mbt", "src/core/delivery_index.mbt", "examples/indexed-monitor/main.mbt",
           "examples/indexed-monitor/moon.pkg", "examples/indexed-monitor/stdio_chunks.c"]


def workload(n, *, wide=False):
    def change(day, revision=0, **kwargs):
        empty = dict(period=day, revision=revision, puts=[], deletes=[], links=[], unlinks=[])
        return {**empty, **kwargs}

    # Include syntax-looking characters in JSON strings at chunk boundaries.
    label = '🌧},\"seen\":[\\\n],\"active\":[{}' if wide else "线路"
    first = [label, "001"]
    parents = [dict(key=first, group=["京"], values=["站台"])]
    children = [[[f"{i:06}", label if wide and i % 255 == 0 else "单"], first] for i in range(n)]
    if wide:
        parents[0]["values"] = ["星🌍" * 12500]
        parents += [dict(key=["店", str(i)], group=["沪"], values=[""]) for i in range(257)]
    return [
        change(1, puts=parents, links=children), change(2), change(3),
        change(4, deletes=[first]), change(4, 1, puts=parents[:1]),
        change(5, deletes=[first]), change(5, 1, puts=parents[:1]),
    ]


def corrupt_at_cuts(page, batch):
    # Recompute the envelope checksum. A failure must come from the decoder
    # or canonical re-encoding, not a stale checksum.
    body, _ = json.loads(page["head"])
    state = json.loads(body)
    assert encode(state) == body and seal(body) == page["head"]
    count = 0
    for i in (255, 256, 511, 512):
        token = encode(state["active"][i])
        assert body.count(token) == 1
        for bad in ('{"kind":"broken_reference",'+token[1:], '{"unexpected":0,'+token[1:],
                    token + ",", "null"):
            head = seal(body.replace(token, bad, 1))
            payload = host.encode(dict(page=dict(page, head=head), batch=batch)).encode()
            result = subprocess.run([host.EXE, "--stdin"], input=payload, capture_output=True,
                                    check=True, timeout=30)
            err = json.loads(result.stdout)
            assert set(err) == {"error"} and err["error"], (i, bad)
            count += 1
    return count


def run(directory, count, tools, rounds, wide=False):
    batches = workload(count, wide=wide)
    with closing(sqlite3.connect(":memory:")) as sql:
        truth = oracle(sql, batches)
    dbfile = directory / f"index-{count}.db"
    request, response = directory / "request", directory / "response"
    stats = {}
    rejected = 0
    receipt = host.ZERO
    for i, (batch, expected) in enumerate(zip(batches, truth)):
        with closing(host.connect(dbfile, create=i == 0)) as db:
            if wide and count == 513 and i == 4:
                rejected = corrupt_at_cuts(host.project(db, batch)[0], batch)
            if rounds and i in (0, 3, 4, 5):
                page, _, _ = host.project(db, batch)
                request.write_bytes(host.encode(dict(page=page, batch=batch)).encode("utf-8"))
                del page
                case = {0:"create", 3:"delete", 4:"repair", 5:"repeat"}[i]
                paths = lambda root: [native(root, "indexed-monitor"), "--stdin"]
                stats[case] = compare(tools, rounds, paths, request, response)
                assert json.loads(response.read_bytes())["report"] == expected
                stats[case].update(input_bytes=request.stat().st_size, output_bytes=response.stat().st_size)
            result = host.apply(db, [batch], expected=i, expected_receipt=receipt)
            assert result["reports"] == [expected], (i, count)
            receipt = result["receipt"]
    with closing(host.connect(dbfile, create=False)) as db:
        assert host.audit(db)["receipt"] == receipt
    assert [v["status"] for v in truth[3:]] == ["alert", "recovered", "recurring", "recovered"]
    assert all(v["checked_links"] == count for v in truth[3:])
    return dict(children=count, wide=wide, reports=len(truth), receipt=receipt,
                **({"damaged_rejected": rejected} if wide else {}),
                evidence=len(truth[3]["evidence"]), measurements=stats)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="second checkout with Native indexed-monitor built")
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--children", type=int, default=20000)
    parser.add_argument("--check-only", action="store_true", help="portable framing and SQL regression tests")
    args = parser.parse_args()
    if not __debug__ or args.children <= 0 or args.rounds < 1:
        parser.error("enable assertions and use positive counts")
    if not args.check_only and not hasattr(os, "wait4"):
        parser.error("RSS timing needs os.wait4. Use --check-only on this platform.")
    tools = {"candidate": ROOT}
    if args.baseline:
        tools = {"baseline": args.baseline.resolve(), **tools}
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        if args.check_only:
            # Missing parent plus two volume findings straddle the 256-entry cut.
            results = [run(path, n, tools, 0, True) for n in (1, 252, 253, 254, 256, 257, 513)]
            print(json.dumps(results, indent=2))
            return
        for repo in tools.values():
            subprocess.run([native(repo, "indexed-monitor"), "[]"], check=True, capture_output=True)
        result = run(path, args.children, tools, args.rounds)
        result.update(platform=platform.platform(), rounds=args.rounds, sources={
            name:{p:sha256((repo / p).read_bytes()).hexdigest() for p in SOURCES if (repo / p).exists()}
            for name, repo in tools.items()})
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
