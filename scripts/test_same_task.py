"""Check the independent orphan oracle and scoring guardrails, without peer packages."""
from pathlib import Path
import tempfile

from benchmark_same_task import fixture, oracle, verify


def reject(function, *args):
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError(f"{function.__name__} accepted a corrupt case")


with tempfile.TemporaryDirectory() as tmp:
    directory = Path(tmp)
    fixture(directory, 1024, 38017, False)
    if oracle(directory, 1024) != []:
        raise AssertionError("Unexpected orphan in the valid control")
    fixture(directory, 1024, 38017, True)
    rows = oracle(directory, 1024)
    if len(rows) != 10 or len({(r, s) for n, r, s in rows}) != 8:
        raise AssertionError("Expected 10 occurrences and 8 distinct keys")
    verify("reordered", rows[::-1], rows)
    reject(verify, "false positive", rows[:1], [])
    reject(verify, "missing", rows[1:], rows)
    reject(verify, "duplicate", rows[1:] + rows[1:2], rows)
    n, region, sku = rows[0]
    reject(verify, "wrong location", [[n + 1, region, sku]] + rows[1:], rows)
    reject(verify, "wrong key", [[n, region, sku + "0"]] + rows[1:], rows)
    reject(verify, "wrong type", [[float(n), region, sku]] + rows[1:], rows)
    path = directory / "catalog.csv"
    lines = path.read_bytes().splitlines(keepends=True)
    lines[-1] = lines[1]
    path.write_bytes(b"".join(lines))
    reject(oracle, directory, 1024)
    print("Same-task oracle and scorer passed, including seven negative controls.")
