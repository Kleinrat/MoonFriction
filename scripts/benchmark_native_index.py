"""Fresh-process sparse-update costs, checked with a separate portable inventory and hashlib."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import tempfile
import time
import zipfile

from benchmark_native import measure
from test_native import digest, encoded_state, reference

ARCHIVE_HASHES = {
    "Windows": "1473a27c7eb31fda282fe7add2c030d542b4705ab82fbcaf4e84aff8d00f64ce",
    "Linux": "b3437dd7bdb872e811dfc5cddba8a0fc39859d17191a1e96428684ad476e9ce3",
    "Darwin": "ee5da482c4667d9aba77f8b3397836eca9578f672fc8ac103478fcfcc9aef71c",
}


def timed(argv, root):
    if hasattr(os, "wait4"):
        return measure(argv, root, 0)
    begin = time.perf_counter_ns()
    p = subprocess.run(argv, cwd=root, timeout=120, capture_output=True, check=True)
    elapsed = time.perf_counter_ns() - begin
    return json.loads(p.stdout), dict(ms=round(elapsed/1e6, 3))


def run(root, binary, rounds, materialize, previous):
    data = root / "data"
    data.mkdir()
    programs = {"portable": binary, "index": binary}
    if previous:
        if digest(previous.read_bytes()) != ARCHIVE_HASHES[platform.system()]:
            raise ValueError("Expected the original v0.44.9 release ZIP for this platform")
        with zipfile.ZipFile(previous) as z:
            old = Path(z.extract("MoonFriction/moonfriction" + (".exe" if os.name == "nt" else ""), root))
        old.chmod(0o755)
        assert subprocess.check_output([old, "--version"]).strip() == b"moonfriction 0.44.9"
        programs["v0.44.9"] = old

    def name(i):
        return f"set-{i//1000}/{i:010d}.csv"

    def row(i, rev):
        return f"id,stock\n{i:010d},{rev}\n".encode()

    original = {name(i):digest(row(i,1)) for i in range(100000)}
    selected = {i for i in range(0,100000,10000)}
    if materialize:
        for i in range(100000):
            path = data / name(i)
            if i % 1000 == 0:
                path.parent.mkdir()
            path.write_bytes(row(i,1))
    delta = {name(i):digest(row(i,2)) for i in sorted(selected)}
    base = reference(original,1)[1]
    revised = {**original, **delta}
    new_root, receipt = reference(revised,2)
    start, end = encoded_state(original,1), encoded_state(revised,2)
    (root/"base").write_bytes(start)
    (root/"edits").write_text(json.dumps(dict(base=base,files=list(delta.items()))),encoding="utf8")
    (root/"list").write_text(json.dumps(list(delta)),encoding="utf8")
    table = dict(system=platform.system(),machine=platform.machine(),kernel=platform.release(),
                 rounds=rounds,entries=100000,files_on_disk=100000 if materialize else 10,
                 input_sha256=digest(start),output_sha256=digest(end),receipt=receipt,
                 binaries={k:digest(v.read_bytes()) for k,v in programs.items()},timings={})
    for i in range(rounds):
        def call(key, *argv, exe=binary):
            output, stats = timed([exe,"shards",*argv],root)
            assert output["ok"] and output["count"] == 100000
            table["timings"].setdefault(key,[]).append(stats)
            return output

        pristine = root/"pristine"
        if i:
            pristine.unlink()
        info = call("import","index","data","base","--expect",base,"--out","pristine")
        assert info["receipt"] == base and info["checkedFiles"] == 0
        for ix in sorted(selected):
            path = data / name(ix)
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(row(ix,2))
        # Always take a fresh copy OUTSIDE the timed operation.
        shutil.copyfile(pristine,root/"cache")
        order = list(programs)
        for key in order[i % len(order):] + order[:i % len(order)]:
            indexed = key == "index"
            args = ["update-index","data","cache"] if indexed else ["update","data","base"]
            args += ["--trusted-changes","edits"]
            if not indexed:
                args += ["--out","result"]
            report = call(key,*args,exe=programs[key])
            assert report["receipt"] == receipt and report["root"] == new_root and report["revision"] == 2
            assert report["checkedFiles"] == report["changedFiles"] == 10 and report["checkedBytes"] == 220
            assert report["coverage"] == "selected"
            if indexed:
                details = table.setdefault("update_io",report["index"])
                assert details == report["index"] and details["pagesRead"] == details["pagesWritten"]
                assert details["pagesRead"] <= 50 and details["bytesWritten"] < len(end)//10
                checked = call("selected","verify-index","data","cache","--expect",receipt,"--paths","list")
                assert checked["checkedFiles"] == 10 and not checked["index"]["pagesWritten"]
                exported = call("export","export-index","data","cache","--expect",receipt,"--out","result")
                assert exported["receipt"] == receipt and exported["checkedFiles"] == 0
            assert (root/"result").read_bytes() == end
            (root/"result").unlink()
        assert (root/"base").read_bytes() == start and pristine.read_bytes()[:8192] != (root/"cache").read_bytes()[:8192]
    if materialize:
        full = call("full_once","verify-index","data","cache","--expect",receipt)
        assert full["coverage"] == "full" and full["checkedFiles"] == len(original)
    table["medians"] = {key:{field:round(median(sample[field] for sample in samples),3)
                             for field in samples[0]} for key,samples in table["timings"].items()}
    return table


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary",type=Path,required=True)
    parser.add_argument("--previous-archive",type=Path,help="Optional official v0.44.9 archive for this host")
    parser.add_argument("--rounds",type=int,default=3)
    parser.add_argument("--all-files",action="store_true",help="Materialize 100,000 files and also verify the full directory once")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 20:
        parser.error("Use 1 to 20 rounds")
    with tempfile.TemporaryDirectory(prefix="mf-sparse-") as tmp:
        print(json.dumps(run(Path(tmp),args.binary.resolve(),args.rounds,args.all_files,args.previous_archive),
                         sort_keys=True,indent=2))
