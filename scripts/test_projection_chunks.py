"""Test an actual large indexed-monitor request, including damaged tuple boundaries."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
import subprocess

from benchmark_index_cascade import workload
import indexed_monitor as host
from test_native_monitor import oracle


def cuts(text, field, records):
    prefix = '"' + field + '":['
    cursor = text.index(prefix, text.index('"page":{')) + len(prefix)
    start = cursor
    for record in records[:-1]:
        part = host.encode(record)
        assert text.startswith(part, cursor)
        cursor += len(part)
        assert text[cursor] == ","
        if len(text[start:cursor].encode("utf-16-le")) > 2 * 16384:
            yield cursor
            start = cursor + 1
        cursor += 1


def invoke(raw):
    result = subprocess.run([host.EXE, "--stdin"], input=raw.encode(), capture_output=True,
                            timeout=30, check=True)
    return result.stdout


def main():
    if not __debug__:
        raise SystemExit("Python assertions must be enabled")
    changes = workload(3671, wide=True)
    with closing(sqlite3.connect(":memory:")) as sql:
        expected = oracle(sql, changes)[4]
    with closing(host.connect(":memory:")) as db:
        host.apply(db, changes[:4])
        batch = changes[4]
        page = host.project(db, batch)[0]
    raw = host.encode(dict(batch=batch, page=page))
    assert len(raw.encode("utf-16-le")) > 2 * 1048576
    # A different top-level order uses the standard whole-document decoder.
    control = invoke(json.dumps(dict(page=page, batch=batch), ensure_ascii=False))
    assert json.loads(control)["report"] == expected
    assert invoke(raw) == control
    assert invoke(json.dumps(dict(batch=batch, page=page))) == control
    refused = 0
    for field in ("links", "seen"):
        boundaries = list(cuts(raw, field, page[field]))
        assert len(boundaries) >= 3
        for position in (boundaries[0], boundaries[1], boundaries[-1]):
            for splice in (",,", ",null,", "", ",["):
                result = json.loads(invoke(raw[:position] + splice + raw[position + 1:]))
                assert set(result) == {"error"} and result["error"], (field, position, splice)
                refused += 1
    print(json.dumps(dict(bytes=len(raw.encode()), reports_checked=3, damaged_rejected=refused,
                          sha256=sha256(control).hexdigest())))


if __name__ == "__main__":
    main()
