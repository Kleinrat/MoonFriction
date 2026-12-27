"""Verify every affected row of an out-of-core CSV package with SQLite, then time the CLI."""
import argparse
import csv
from hashlib import sha256
from itertools import islice
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import tempfile

from benchmark_external import normalize_error
from benchmark_native import measure

ROOT = Path(__file__).resolve().parents[1]
REGIONS = ["东", "west", "comma,here", "東京", "café", "🚊", 'say "ok"']
BASE = 9007199254740992


def generate(root, n):
    products = n // 10
    resources = []
    # The last catalog record is a duplicate. Some orders are orphans.
    # Only SQLite below decides which rows to expect in the final report.
    for table, count in (("catalog", products), ("orders", n-products)):
        keys = ["region", "sku"]
        schema = dict(fields=[dict(name="region", type="string"),
                              dict(name="sku", type="integer"), dict(name="note", type="string")])
        if table == "catalog":
            schema["primaryKey"] = keys
        else:
            schema["foreignKeys"] = [dict(fields=keys, reference=dict(resource="catalog", fields=keys))]
        filename = root / (table + ".csv")
        resources.append(dict(name=table, path=filename.name, schema=schema))
        with filename.open("w", encoding="utf8", newline="") as f:
            out = csv.writer(f)
            out.writerow(["region", "sku", "note"])
            for i in range(count):
                if table == "catalog":
                    k = i % (products - 1)
                    region = REGIONS[k % len(REGIONS)]
                else:
                    k = (i * 73 + 5) % (products - 1)
                    region = REGIONS[(k + int(i % 7567 == 0)) % len(REGIONS)]
                sku = ("00" if table == "orders" and i % 5 == 0 else "") + str(BASE+k)
                out.writerow([region, sku, "a\r\nb" if i % 7567 == 0 else ""])
    (root / "datapackage.json").write_text(json.dumps({"resources": resources}), encoding="utf8")


def oracle(root):
    # Re-read the generated files, including record spans, instead of consulting
    # generator indices or trusting MoonFriction to identify the bad rows.
    with sqlite3.connect(str(root / "oracle.sqlite")) as db:
        db.executescript("""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            PRAGMA temp_store=FILE;
            CREATE TABLE catalog(id INTEGER PRIMARY KEY, r TEXT, sku INTEGER, lo INTEGER, hi INTEGER);
            CREATE TABLE orders(id INTEGER PRIMARY KEY, r TEXT, sku INTEGER, lo INTEGER, hi INTEGER);
        """)
        for table in ("catalog", "orders"):
            with (root / (table + ".csv")).open(encoding="utf8", newline="") as f:
                rdr = csv.reader(f, strict=True)
                assert next(rdr) == ["region", "sku", "note"]

                def rows():
                    for row, (region, sku, _) in enumerate(rdr, 1):
                        yield row, region, int(sku), rows.lo, rdr.line_num
                        rows.lo = rdr.line_num + 1

                rows.lo = rdr.line_num + 1
                source = rows()
                while batch := list(islice(source, 10000)):
                    db.executemany("INSERT INTO " + table + " VALUES (?,?,?,?,?)", batch)
        db.execute("CREATE INDEX pairs ON catalog(r,sku)")
        expected = []
        for row, lo, hi, first, last in db.execute("""
            SELECT c.id,c.lo,c.hi,f.lo,f.hi FROM catalog c JOIN catalog f
              ON f.id=(SELECT min(id) FROM catalog WHERE r=c.r AND sku=c.sku)
            WHERE c.id!=f.id"""):
            expected.append(("primary-key-duplicate", "catalog", "region, sku", row, "catalog.csv",
                             lo, hi, "catalog.csv", first, last))
        for row, lo, hi in db.execute("""
            SELECT id,lo,hi FROM orders o WHERE NOT EXISTS
              (SELECT 1 FROM catalog c WHERE c.r=o.r AND c.sku=o.sku)"""):
            expected.append(("foreign-key", "orders", "region, sku", row, "orders.csv", lo, hi))
        return sorted(expected)


def checksum(path):
    h = sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def diagnostic_digest(rows):
    return sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def input_digests(root):
    inputs = {f.name: dict(bytes=f.stat().st_size, sha256=checksum(f))
              for f in sorted(root.glob("*.csv"))}
    return inputs, checksum(root / "datapackage.json")


def run(exe, n, memory, rounds, compare, require_merge=False):
    with tempfile.TemporaryDirectory(prefix="mf-external-") as work:
        root = Path(work)
        generate(root, n)
        expected = oracle(root)
        assert 1 < len(expected) <= 10000
        inputs, descriptor = input_digests(root)
        rss = "wait4 ru_maxrss (bytes)" if sys.platform == "darwin" else "wait4 ru_maxrss (KiB)"
        if sys.platform == "linux":
            rss = "GNU time %M (KiB)"
        timing = dict(clock="perf_counter_ns", scope="Popen through wait4, including CLI output",
                      includes_gnu_time=sys.platform == "linux", peak_rss=rss,
                      input_check="SHA-256 before timing and after each CLI, outside timed intervals",
                      cache="not cleared", order="alternate each round, native first in round 1")
        evidence = dict(rows=n, rounds=rounds, memory_mib=memory, partitions=1, max_errors=10000,
                        require_merge=require_merge, timing=timing, python=platform.python_version(),
                        inputs=inputs, datapackage_sha256=descriptor, sqlite=sqlite3.sqlite_version,
                        machine=platform.machine(), system=platform.system(), kernel=platform.release(),
                        binary_sha256=checksum(exe), oracle_errors=len(expected),
                        oracle_sha256=diagnostic_digest(expected), diagnostics_sha256={}, measurements={})
        scratch = root / "scratch"
        scratch.mkdir()
        hosts = {"native": [exe, "validate", "datapackage.json", "--external"]}
        if compare:
            evidence["node"] = subprocess.check_output(["node", "--version"], text=True).strip()
            evidence["js_api_sha256"] = checksum(ROOT / "_build/js/release/build/src/api/api.js")
            hosts["node"] = ["node", ROOT / "scripts/cli.mjs", "validate-external", "datapackage.json"]
        else:
            timing["order"] = "native only"
        for i in range(rounds):
            for name in (list(hosts) if i % 2 == 0 else list(reversed(hosts))):
                data, stats = measure([*hosts[name], "--temp-dir", scratch,
                                       "--max-errors", "10000", "--memory-mib", str(memory)], root, 1)
                assert not data["ok"] and data["complete"] and data["error_count"] == len(expected)
                assert [x["rows"] for x in data["resources"]] == [n//10, n-n//10]
                actual = []
                for err in data["errors"]:
                    key = normalize_error(err)
                    if "firstOccurrence" in err:
                        loc = err["firstOccurrence"]
                        key += (loc["path"], loc["startLine"], loc["endLine"])
                    actual.append(key)
                actual.sort()
                assert actual == expected, (len(actual), expected[:1], actual[:1])
                evidence["diagnostics_sha256"].setdefault(name, []).append(diagnostic_digest(actual))
                assert input_digests(root) == (inputs, descriptor), "Benchmark inputs changed"
                assert not list(scratch.iterdir())
                if name == "native":
                    assert data["stats"]["partitions"] == evidence["partitions"]
                    assert data["stats"]["sortBufferBytes"] == memory * 1048576
                if require_merge:
                    assert data["stats"]["runs"] > 1 and data["stats"]["merges"] > 0, "Use more rows or a smaller buffer"
                evidence["measurements"].setdefault(name, []).append({**stats, **data["stats"]})
        return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--rows", type=int, default=100000)
    parser.add_argument("--memory-mib", type=int, default=4)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--compare-node", action="store_true")
    parser.add_argument("--require-merge", action="store_true", help="Require an actual disk merge for every host")
    args = parser.parse_args()
    if not (100000 <= args.rows <= 50000000 and 1 <= args.memory_mib <= 256 and args.rounds > 0):
        parser.error("Use 100000..50000000 rows, 1..256 MiB and positive rounds.")
    print(json.dumps(run(args.binary.resolve(), args.rows, args.memory_mib,
                         args.rounds, args.compare_node, args.require_merge), indent=2, sort_keys=True))
