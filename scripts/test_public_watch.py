"""Offline tests for the published regional slice and explicitly controlled failures."""
from contextlib import redirect_stdout, redirect_stderr
import copy
from http.client import HTTPResponse
import io
import os
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler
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


def test_http(tmp):
    def response(headers, body, status=200):
        wire = f"HTTP/1.1 {status} test\r\n{headers}\r\n\r\n".encode() + body
        reply = HTTPResponse(SimpleNamespace(makefile=lambda *args: io.BytesIO(wire)))
        reply.begin()
        return reply

    def ok():
        return response("Content-Length: 2", b"[]")

    # No credential is sent to raw CSV storage or on an HTTP redirect.
    raw = "https://raw.githubusercontent.com/example/airports.csv"
    with patch.object(watch, "urlopen", side_effect=[ok(), ok()]) as send:
        for url in [watch.COMMITS, raw]:
            assert watch.fetch(url, 2, api_token="dummy") == b"[]"
        req, csv_req = [call.args[0] for call in send.call_args_list]
        assert req.get_header("Authorization") == "Bearer dummy"
        other = HTTPRedirectHandler().redirect_request(req, None, 302, "", {}, raw)
        assert not other.has_header("Authorization") and not csv_req.has_header("Authorization")

    def partial():
        return response("Content-Length: 2", b"[")

    with patch.object(watch, "urlopen", side_effect=[partial(), watch.IncompleteRead(b"[", 1), ok()]), patch.object(watch.time, "sleep") as sleep:
        assert watch.fetch(raw, 2) == b"[]"
        assert [c.args[0] for c in sleep.call_args_list] == [1, 2]
    with patch.object(watch, "urlopen", side_effect=[partial(), partial(), partial()]) as send, patch.object(watch.time, "sleep"):
        rejects(lambda: watch.fetch(raw, 2), "incomplete response")
        assert send.call_count == 3
    with patch.object(watch, "urlopen", return_value=ok()) as send:
        rejects(lambda: watch.fetch(raw, 1), "oversized response")
        assert send.call_count == 1

    # A retry may return a syntactically valid prefix. Its own length alone
    # cannot prove completeness when the server sent a range or no framing.
    for headers, status, reason in [
        ("Content-Length: 2", 206, "full HTTP 200"),
        ("Content-Length: 2\r\nContent-Range: bytes 0-1/3", 206, "full HTTP 200"),
        ("Content-Length: 2\r\ncontent-range: bytes 0-1/3", 200, "full HTTP 200"),
        ("Connection: close", 200, "Content-Length"),
        ("Content-Length: 2\r\nContent-Length: 3", 200, "Content-Length"),
        ("Content-Length: 2, 3", 200, "Content-Length"),
        ("Transfer-Encoding: chunked\r\nContent-Length: 2", 200, "transfer encoding"),
    ]:
        with patch.object(watch, "urlopen", side_effect=[partial(), response(headers, b"[]", status)]), \
                patch.object(watch.time, "sleep"):
            rejects(lambda: watch.fetch(raw, 3), reason)

    def chunked(body):
        return response("Transfer-Encoding: chunked", body)

    chunks = b"1\r\n[\r\n1\r\n]\r\n"
    for cut in (b"2\r\n[", chunks, chunks + b"0", chunks + b"0\r\n"):
        with patch.object(watch, "urlopen", side_effect=[chunked(cut) for _ in range(3)]) as send, \
                patch.object(watch.time, "sleep"):
            try:
                watch.fetch(raw, 2)
            except watch.IncompleteRead:
                assert send.call_count == 3
            else:
                raise AssertionError("accepted truncated chunked response")
    with patch.object(watch, "urlopen", side_effect=[chunked(chunks), chunked(chunks + b"0\r\n\r\n")]), \
            patch.object(watch.time, "sleep") as sleep:
        assert watch.fetch(raw, 2) == b"[]"
        sleep.assert_called_once_with(1)

    # A short reset is retried. An exhausted quota must fail visibly even
    # with --warn-on-alert, without fetching stale data or leaking credentials.
    short = HTTPError(watch.COMMITS, 429, "rate limit", {"Retry-After":"4"}, io.BytesIO())
    with patch.object(watch, "urlopen", side_effect=[short, ok()]), patch.object(watch.time, "sleep") as sleep:
        assert watch.fetch(watch.COMMITS, 2) == b"[]"
        sleep.assert_called_once_with(4)
    out = tmp / "quota"
    long = HTTPError(watch.COMMITS, 403, "rate limit exceeded",
                     {"X-RateLimit-Remaining":"0", "X-RateLimit-Reset":"9999999999"}, io.BytesIO())
    log = io.StringIO()
    with patch.object(watch, "urlopen", side_effect=long) as send, redirect_stderr(log), \
            patch.dict(os.environ, {"MF_WATCH_GITHUB_TOKEN":"dummy"}):
        assert watch.main(["--live", "--warn-on-alert", "--output", str(out)]) == 2
        assert "MF_WATCH_GITHUB_TOKEN" not in os.environ
        assert send.call_count == 1
    failure = (out / "failure.json").read_text(encoding="utf8")
    assert "dummy" not in log.getvalue() + failure
    result = json.loads(failure)
    assert result["http_status"] == 403 and result["rate_limited"] and result["stage"] == "commit list"
    assert not (out / "report.json").exists()


def main(tmp):
    test_http(tmp)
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
    original_last = last.read_bytes()
    lines = original_last.splitlines(keepends=True)
    data = b"".join(lines[:1] + lines[2:])
    last.write_bytes(data)
    inputs[-1].update(sha256=watch.sha(data), bytes=len(data))
    alert = watch.analyze(controlled, controlled, inputs, "sample")
    assert alert["flagged_deliveries"] == 1 and alert["pairs"][-1]["removed"] == 1

    # A second day without the same ID has no adjacent removal. It must
    # still be compared with the last healthy snapshot, not yesterday.
    middle = controlled / (inputs[1]["commit"] + ".csv")
    lines = middle.read_bytes().splitlines(keepends=True)
    data = b"".join(lines[:1] + lines[2:])
    middle.write_bytes(data)
    inputs[1].update(sha256=watch.sha(data), bytes=len(data))
    ongoing = watch.analyze(controlled, controlled, inputs, "sample")
    assert ongoing["flagged_deliveries"] == 2 and ongoing["pairs"][-1]["removed"] == 0
    history = json.loads((controlled / "monitor.json").read_bytes())["timeline"]
    assert history[-1]["baseline"] == [history[0]["delivery"]]
    assert history[-1]["missing"] == history[1]["missing"] and len(history[-1]["missing"]) == 1

    saved = json.loads((controlled / "monitor.json").read_bytes())
    saved["timeline"][-1]["missing"][0]["key"] = ["99999999"]
    with patch.object(watch, "cli", side_effect=[saved,
              json.loads((controlled / "diff-1.json").read_bytes())]):
        rejects(lambda: watch.analyze(controlled, controlled, inputs, "sample"), "monitor missing IDs")

    # Restoring the ID closes the incident, without hiding yesterday's
    # alert from a --fail-on-history run.
    last.write_bytes(original_last)
    inputs[-1].update(sha256=watch.sha(original_last), bytes=len(original_last))
    restored = watch.analyze(controlled, controlled, inputs, "sample")
    timeline = json.loads((controlled / "monitor.json").read_bytes())["timeline"]
    assert restored["flagged_deliveries"] == 1
    assert timeline[-1]["status"] == "recovered" and timeline[-1]["ok"]
    assert not timeline[-1]["missing"] and timeline[-1]["baseline"] == [timeline[0]["delivery"]]

    # Tamper after the CLI ran. A correct adjacent diff must never mask
    # a wrong monitor verdict, even for a scheduled warning-only run.
    real_cli = watch.cli

    def wrong_monitor(folder, name, operation, *args):
        payload = real_cli(folder, name, operation, *args)
        if operation == "monitor":
            payload["timeline"][-1]["volume"]["total"]["median"] += 1
        return payload

    bad = tmp / "wrong-monitor"
    with patch.object(watch, "cli", side_effect=wrong_monitor), redirect_stderr(io.StringIO()):
        assert watch.main(["--sample", "--warn-on-alert", "--output", str(bad)]) == 2
    assert "monitor volume mismatch" in (bad / "failure.json").read_text(encoding="utf8")
    assert not (bad / "report.json").exists()

    # Only an explicitly opted-in, completed report may turn an alert into
    # a warning. The alert and all supporting data must survive unchanged.
    for name, options, code in [("strict", [], 1), ("notify", ["--warn-on-alert"], 0)]:
        log = io.StringIO()
        with patch.object(watch, "analyze", return_value=alert), redirect_stdout(log):
            assert watch.main(["--sample", "--output", str(tmp / name), *options]) == code
        assert ("::warning " in log.getvalue()) == bool(options)
        assert json.loads((tmp / name / "report.json").read_bytes()) == alert
    failed = invoke(tmp / "bad-hash", 2, "--pinned", "--offline", "--cache", cache, "--warn-on-alert")
    assert not failed["complete"] and "SHA-256" in failed["reason"]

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
