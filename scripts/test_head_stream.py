"""Exercise UTF-16 cuts in a Native patch, including escaped JSON inside the head."""
from contextlib import closing
import json
import sqlite3
import subprocess

import indexed_monitor as host
from test_delivery_head_compat import batch, encode, seal
from test_native_monitor import oracle


def invoke(pad):
    child = '0' + 'x' * pad + '🌍\\"],\n"head":"'
    links = [[[child], ["a"]]] + [[[str(i)], ["a"]] for i in range(1, 256)]
    change = batch(1, links=links)
    page = dict(head="", sequence=0, links=[], originals=[], rows=[], seen=[])
    raw = host.encode(dict(page=page, batch=change)).encode()
    result = subprocess.run([host.EXE, "--stdin"], input=raw, capture_output=True,
                            check=True, timeout=30)
    patch = json.loads(result.stdout)
    with closing(sqlite3.connect(":memory:")) as db:
        assert patch["report"] == oracle(db, [change])[0]
    head = patch["head"]
    body, _ = json.loads(head)
    assert seal(body) == head
    assert json.loads(body)["active"] == patch["report"]["evidence"]
    assert (encode(patch) + "\n").encode() == result.stdout
    return len(head[:head.index("🌍")].encode("utf-16-le")) // 2


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Python assertions must be enabled")
    start = invoke(0)
    for boundary in (16384, 32768):
        for position in (boundary - 2, boundary - 1, boundary):
            assert invoke(position - start) == position
    print("Passed 6 UTF-16 boundary cases and the unpadded reference.")
