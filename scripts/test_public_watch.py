"""Offline tests for the published regional slice and explicitly controlled failures."""
import copy
from datetime import timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import public_watch as watch


def invoke(out, status, *args):
    result = subprocess.run([sys.executable, watch.__file__, *args, "--output", out],
                            capture_output=True, timeout=60)
    assert result.returncode == status, (result.returncode, result.stderr)
    report = out / ("failure.json" if status == 2 else "report.json")
    return json.loads(report.read_bytes())


def rejects(action, reason):
    try:
        action()
    except ValueError as error:
        assert reason in str(error), str(error)
    else:
        raise AssertionError(f"unexpected success: {reason}")


def main(tmp):
    commits = [dict(sha=s["commit"], commit={"committer":{"date":s["utc"]}}) for s in watch.PINNED]
    now = watch.timestamp(watch.PINNED[-1]["utc"])
    revisions = watch.latest(commits[::-1] + commits[:1], now)
    assert [s["commit"] for s in revisions] == [s["commit"] for s in watch.PINNED]
    rejects(lambda: watch.latest(commits, now + timedelta(days=4)), "72 hours")
    rejects(lambda: watch.latest(commits[:2], now), "three distinct")
    rejects(lambda: watch.latest(commits, now - timedelta(days=1)), "future")

    out = tmp / "published"
    result = invoke(out, 0, "--sample", "--offline")
    assert result["scope"] == "US-AR + UZ-QR" and result["flagged_deliveries"] == 0
    assert [x["rows"] for x in result["inputs"]] == [797, 797, 798]
    assert [x["status"] for x in result["inputs"]] == ["warming_up", "warming_up", "normal"]
    assert [[x[k] for k in ("added","removed","changed","unchanged")] for x in result["pairs"]] == [
        [0,0,0,797], [1,0,1,796]]
    assert result["pairs"][-1]["type_changes"] == [dict(id="16383", before="small_airport", after="closed",
                                                        old_lines=[228,228], new_lines=[228,228])]
    assert result["pairs"][-1]["same_size_changes"] == [
        dict(type="small_airport", rows=446, entered=["613521"], left=["16383"])]
    report = json.loads((out / "diff-2.json").read_bytes())["report"]
    assert report["added"][0]["key"] == ["613521"]
    for key in ("changed", "added", "unchanged"):
        tampered = copy.deepcopy(report)
        tampered[key] = 800 if key == "unchanged" else []
        rejects(lambda: watch.verify(tampered, report, 797, 798), key)
    tampered = copy.deepcopy(report)
    tampered["changed"][0]["new_lines"][0] += 1
    rejects(lambda: watch.verify(tampered, report, 797, 798), "changed")

    cache = tmp / "cache"
    cache.mkdir()
    (cache / (watch.PINNED[0]["commit"]+".csv")).write_bytes(b"damaged")
    failed = invoke(tmp / "corrupt", 2, "--pinned", "--offline", "--cache", cache)
    assert not failed["complete"] and "SHA-256" in failed["reason"]
    assert not (tmp / "corrupt/report.json").exists()

    # Controlled deletion for the alert path only. Never included in published observations.
    controlled = tmp / "controlled"
    controlled.mkdir()
    inputs = watch.prepare(watch.PINNED, controlled, cache, "sample", True)
    last = controlled / (inputs[-1]["commit"] + ".csv")
    lines = last.read_bytes().splitlines(keepends=True)
    data = b"".join(lines[:1] + lines[2:])
    last.write_bytes(data)
    inputs[-1].update(sha256=watch.sha(data), bytes=len(data))
    alert = watch.analyze(controlled, controlled, inputs, "sample")
    assert alert["flagged_deliveries"] == 1 and alert["pairs"][-1]["removed"] == 1

    # Live network failure must stop the run without silently using bundled files.
    with patch.object(watch, "fetch", side_effect=ValueError("unavailable")):
        rejects(lambda: watch.run(SimpleNamespace(live=True, sample=False), tmp), "unavailable")
        assert not (tmp / "report.json").exists()
    print("OurAirports offline sample, SQLite, alert and failure checks passed")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    with tempfile.TemporaryDirectory() as directory:
        main(Path(directory))
