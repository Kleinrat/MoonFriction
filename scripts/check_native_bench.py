"""Audit external (--compare-node or --baseline-binary, with --require-merge) or index JSON.

Uses only the Python standard library. No CLI, database or test files are required.
Use --baseline to compare inputs and results with a separate run of the same fixture.
This checks the recorded measurements for consistency. It cannot remeasure process costs.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from statistics import median
import re
import sys


# The previous 10M-row run used these exact UTF-8 files. Check their recorded
# hashes without regenerating the CSVs. Lengths and diagnostics are derived below.
CSV_10M = {
    "catalog.csv": "6772961ecb1c7c5abdb6515d47183079936edfb64426feb6f4c9e9271c154d53",
    "orders.csv": "33c6e486cb142a503589ed083c6a3903de6a222727f7797af1d991470b87b445",
}

# SHA-256 of the executable inside each v0.44.9 release ZIP. The benchmark
# separately verifies the digest of the whole archive before extraction.
PREVIOUS_BINARY = {
    "Darwin": "410f63e863c5c3dd6eb84ef050f490a4261e6ebf753b8d79e68a64d99434148e",
    "Linux": "14d92510df15fe134358b86d5cdd6bb9c3e3c5aaaf5485a00e98f37dfe161ae2",
    "Windows": "7513649a12699dbed56e82e3b6af44d13a3510d78f81528192f05446bf1c2768",
}


def check(test, label):
    if not test:
        raise ValueError(label)


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "duplicate JSON member")
    return result


def load(name):
    raw = sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    check(isinstance(data, dict), "expected a benchmark object")
    return data, sha256(raw).hexdigest()


def digest(value):
    check(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid SHA-256")
    return value


def summaries(rows, count, fields):
    check(type(count) is int and count > 0 and isinstance(rows, list) and len(rows) == count,
          "wrong sample count")
    out = {}
    for key in fields:
        values = [row[key] for row in rows]
        check(all(type(x) in (int, float) and isfinite(x) and x >= 0 for x in values), "invalid counter")
        if key in ("ms", "rss_mib"):
            check(min(values) > 0, "non-positive process measurement")
        else:
            check(all(type(x) is int for x in values), "non-integral file or run counter")
        out[key] = median(values)
    return out


def mixed_orders(orders, catalog, sizes, cycle, bad):
    def occurrences(offset):
        return len(range(offset, orders, 30000))

    def notes_before(i):
        full, tail = divmod(i, 100)
        return 4 * full + min(4, (tail + 1) // 2)

    profile = dict(zip(("wrong_pair", "unknown_region", "unknown_sku", "unknown_both",
                        "blank_region", "blank_sku", "blank_both"), map(occurrences, range(7))))
    profile["hot_valid"] = (orders + 3) // 4 - occurrences(0) - occurrences(4)
    profile["multiline"] = notes_before(orders)
    # Sixteen-digit integers, two separators and CRLF. Every fifth integer has
    # two extra zeros. The missing SKU at offset 5 would have included zeros.
    size = len(b"region,sku,note\r\n") + orders * 20 + 2 * ((orders + 4) // 5)
    size -= 18 * occurrences(5) + 16 * occurrences(6)
    size += notes_before(orders) * len('"a,\r\n""b""\n東京"'.encode())

    # Sum the cyclic region lengths between SKU wraps. Every fourth record
    # replaces the usual region with the quoted hot-key region.
    period = catalog - 8
    i = 0
    while i < orders:
        start = (73 * i + 5) % period
        length = min(orders - i, (period - start + 72) // 73)
        offset = -i % 4
        hot = len(range(offset, length, 4))
        size += cycle(length, start, 73) + hot * sizes[2] - cycle(hot, start + offset * 73, 292)
        i += length
    for first in range(0, orders, 30000):
        # Special regions on the first seven rows, including two absent fields.
        for offset, width in ((0, sizes[0]), (1, len("unknown")), (3, len("unknown")), (4, 0), (6, 0)):
            i = first + offset
            if i < orders:
                size += width - sizes[2 if i % 4 == 0 else ((73 * i + 5) % period) % 7]
        for i in range(first, min(first + 4, orders)):
            lo = 2 + i + 2 * notes_before(i)
            hi = lo + 2 * (notes_before(i + 1) - notes_before(i))
            bad.append(("foreign-key", "orders", "region, sku", i + 1, "orders.csv", lo, hi))
    return size, profile


def independent_fixture(total, scenario="classic"):
    # Count bytes by modular cycles. No CSV generator or database is used.
    catalog = total // 10
    orders = total - catalog
    period = catalog - 1
    labels = ['东', 'west', '"comma,here"', '東京', 'café', '🚊', '"say ""ok"""']
    sizes = [len(x.encode()) for x in labels]

    def cycle(count, start, step):
        blocks, rest = divmod(count, 7)
        return blocks * sum(sizes) + sum(sizes[(start + j * step) % 7] for j in range(rest))

    def fixed(count):
        # Two commas, one sixteen-digit SKU, CRLF, and an occasional quoted multiline note.
        return len(b"region,sku,note\r\n") + 20 * count + 6 * ((count + 7566) // 7567)

    catalog_bytes = fixed(catalog) + cycle(period, 0, 1) + sizes[0]
    last = catalog + 1 + (period + 7566) // 7567
    bad = [("primary-key-duplicate", "catalog", "region, sku", catalog, "catalog.csv",
            last, last + int(period % 7567 == 0), "catalog.csv", 2, 3)]
    if scenario == "mixed":
        order_bytes, profile = mixed_orders(orders, catalog, sizes, cycle, bad)
        return dict(csv_bytes={"catalog.csv": catalog_bytes, "orders.csv": order_bytes},
                    duplicate_keys=1, foreign_keys=len(bad) - 1, order_profile=profile,
                    errors=len(bad), diagnostics_sha256=sha256(
                        json.dumps(sorted(bad), separators=(",", ":")).encode()).hexdigest())
    order_bytes = fixed(orders) + 2 * ((orders + 4) // 5)
    # On an interval without a SKU wrap, the region code advances by 73 modulo 7.
    i = 0
    while i < orders:
        start = (73 * i + 5) % period
        run = min(orders - i, (period - start + 72) // 73)
        order_bytes += cycle(run, start, 73)
        i += run

    pairs = set()
    for prior, i in enumerate(range(0, orders, 7567)):
        region = ((73 * i + 5) % period) % 7
        changed = (region + 1) % 7
        pairs.add((region, changed))
        order_bytes += sizes[changed] - sizes[region]
        lo = i + 2 + prior
        bad.append(("foreign-key", "orders", "region, sku", i + 1, "orders.csv", lo, lo + 1))
    diagnostic_hash = sha256(json.dumps(sorted(bad), separators=(",", ":")).encode()).hexdigest()
    return dict(csv_bytes={"catalog.csv": catalog_bytes, "orders.csv": order_bytes},
                duplicate_keys=1, foreign_keys=len(bad) - 1, region_mismatch_pairs=len(pairs),
                errors=len(bad), diagnostics_sha256=diagnostic_hash)


def descriptor_hash():
    keys = ["region", "sku"]
    fields = [{"name": "region", "type": "string"}, {"name": "sku", "type": "integer"},
              {"name": "note", "type": "string"}]
    link = dict(fields=keys, reference=dict(resource="catalog", fields=keys))
    package = dict(resources=[
        dict(name="catalog", path="catalog.csv", schema=dict(fields=fields, primaryKey=keys)),
        dict(name="orders", path="orders.csv", schema=dict(fields=fields, foreignKeys=[link]))])
    return sha256(json.dumps(package).encode()).hexdigest()


def external(raw, baseline):
    total = raw["rows"]
    check(type(total) is int and 100000 <= total <= 50000000, "unexpected row count")
    scenario = raw.get("scenario", "classic")
    check(scenario in ("classic", "mixed"), "unexpected scenario")
    fixture = independent_fixture(total, scenario)
    if scenario == "mixed":
        check(raw["order_profile"] == fixture["order_profile"], "wrong mixed order profile")
    check(fixture["errors"] == raw["oracle_errors"], "wrong oracle error total")
    check(fixture["diagnostics_sha256"] == raw["oracle_sha256"], "wrong oracle line spans or errors")
    check(set(raw["inputs"]) == set(fixture["csv_bytes"]), "unexpected set of CSVs")
    csv_hashes = {}
    for file, size in fixture["csv_bytes"].items():
        check(raw["inputs"][file]["bytes"] == size, "CSV length mismatch")
        csv_hashes[file] = digest(raw["inputs"][file]["sha256"])
    memory = raw["memory_mib"]
    check(type(memory) is int and 1 <= memory <= 256, "invalid sort setting")
    hosts = raw["measurements"]
    check(isinstance(hosts, dict) and set(hosts) in ({"native", "node"}, {"native", "baseline"}),
          "expected a two-host comparison")
    rounds = raw["rounds"]
    check(raw["datapackage_sha256"] == descriptor_hash(), "package descriptor mismatch")
    check(type(raw["partitions"]) is int and raw["partitions"] == 1 and raw["max_errors"] == 10000,
          "unexpected benchmark flags")
    check(set(raw["diagnostics_sha256"]) == set(hosts), "missing diagnostic records")
    check(raw["require_merge"] is True, "expected --require-merge")
    check(raw["timing"]["clock"] == "perf_counter_ns", "unexpected timing clock")
    check(raw["timing"]["cache"] == "not cleared" and
          raw["timing"]["scope"] == "Popen through wait4, including CLI output", "unexpected timing scope")
    check(raw["timing"]["order"] == "alternate each round, native first in round 1", "unexpected host order")
    check(raw["timing"]["input_check"] == "SHA-256 before timing and after each CLI, outside timed intervals",
          "missing per-host input check")
    rss_method = {"Darwin": "wait4 ru_maxrss (bytes)", "Linux": "GNU time %M (KiB)"}
    check(raw["timing"]["peak_rss"] == rss_method[raw["system"]], "unexpected RSS method")
    check(raw["timing"]["includes_gnu_time"] is (raw["system"] == "Linux"), "unexpected timer wrapper")
    if "node" in hosts:
        check(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", raw["node"]), "missing Node version")
        comparison = dict(node=raw["node"], js_api_sha256=digest(raw["js_api_sha256"]))
    else:
        check(isinstance(raw["versions"], dict) and set(raw["versions"]) == set(hosts) and
              all(isinstance(v, str) and re.fullmatch(r"moonfriction \d+\.\d+\.\d+\S*", v)
                  for v in raw["versions"].values()),
              "missing native versions")
        comparison = dict(versions=raw["versions"], baseline_binary_sha256=digest(raw["baseline_binary_sha256"]))
    medians = {}
    for host, samples in hosts.items():
        medians[host] = summaries(samples, rounds, ["ms", "rss_mib", "peakTempBytes", "merges", "runs"])
        check(raw["diagnostics_sha256"][host] == [fixture["diagnostics_sha256"]] * rounds,
              "host diagnostic digest differs from independent result")
        for row in samples:
            check(row["merges"] > 0 and row["runs"] > 1 and row["peakTempBytes"] > 0, "required merge missing")
            if host != "node":
                check(row["partitions"] == 1 and row["sortBufferBytes"] == memory * 1048576,
                      "native budget or partition mismatch")
                check(type(row["journalBytes"]) is int and 0 <= row["journalBytes"] <= row["peakTempBytes"],
                      "invalid diagnostic journal size")
    if scenario == "mixed" or "baseline" in hosts or "complete" in raw:
        check(raw["complete"] is True, "unfinished checkpoint")
        peer = "baseline" if "baseline" in hosts else "node"
        order = [host for i in range(rounds)
                 for host in (("native", peer) if i % 2 == 0 else (peer, "native"))]
        check(raw["execution_order"] == order, "wrong execution order")
        check(raw["medians"] == medians, "incorrect stored medians")
    if baseline is not None:
        for field in ("rows", "inputs", "oracle_sha256", "oracle_errors", "memory_mib"):
            check(raw[field] == baseline[field], "baseline mismatch in " + field)
        if "datapackage_sha256" in baseline:
            check(raw["datapackage_sha256"] == baseline["datapackage_sha256"], "baseline descriptor mismatch")
    pinned = total == 10000000 and scenario == "classic"
    if pinned:
        check(csv_hashes == CSV_10M, "unexpected 10M-row CSV hashes")
    return dict(workload="external", rows=total, rounds=rounds, memory_mib=memory, **comparison,
                independent=fixture, csv_sha256=csv_hashes, descriptor_sha256=descriptor_hash(),
                binary_sha256=digest(raw["binary_sha256"]), medians=medians,
                matching_host_diagnostics=2 * rounds, csv_hashes_match_baseline=True if baseline is not None else None,
                scope="CSV lengths and diagnostics derived by arithmetic. CSV digests are read from the record "
                      + ("and compared with pinned hashes for 10M rows." if pinned else "without pinned hashes."))


def inventory():
    # Reconstruct the two canonical JSON digests and the revision-2 MFD1
    # receipt in path order. No directory, CSV or manifest is written.
    def hash_text(value):
        return sha256(value.encode("ascii")).hexdigest()

    manifests = [sha256(f'{{"format":"MFD1-json-v1","revision":{rev},"files":['.encode("ascii"))
                 for rev in (1, 2)]
    leaves = []
    for folder in sorted(f"set-{i}/" for i in range(100)):
        group = int(folder[4:-1])
        for i in range(group * 1000, (group + 1) * 1000):
            path = f"{folder}{i:010d}.csv"
            row = f"id,stock\n{i:010d},"
            old = hash_text(row + "1\n")
            new = hash_text(row + "2\n") if i % 10000 == 0 else old
            for manifest, checksum in zip(manifests, (old, new)):
                if leaves:
                    manifest.update(b",")
                manifest.update(f'["{path}","{checksum}"]'.encode("ascii"))
            leaves.append(hash_text(f"mfd1/leaf/{new}/{path}"))
    for manifest in manifests:
        manifest.update(b"]}\n")
    level = 0
    while len(leaves) > 1:
        level += 1
        leaves = [hash_text(f"mfd1/node/{level}/{i // 16}/" + "".join(leaves[i:i + 16]))
                  for i in range(0, len(leaves), 16)]
    return dict(input_sha256=manifests[0].hexdigest(), output_sha256=manifests[1].hexdigest(),
                receipt=hash_text("mfd1/receipt/100000/2/" + leaves[0]))


def index_layout():
    # Compute serialized lengths from page widths and pointer digit counts.
    # The inventory sorts UTF-8 path names, so set-10 follows set-1.
    folders = sorted(range(100), key=lambda i: f"set-{i}/")
    hits = {1000 * folders.index(i) for i in range(0, 100, 10)}

    def width(i):
        return len(f"set-{folders[i // 1000]}/0000000000.csv")

    def row_size(entry):
        n, offset, size = entry
        row = ["x" * n, "y" * 64, offset, size, "z" * 64 if offset else ""]
        return len(json.dumps(row, separators=(",", ":"))) + 1

    def layer(initial_size, edited):
        rows = []
        size = 100000
        cursor = initial_size
        selected = hits
        pages = []
        read = 8192
        while size > 1:
            changed = {i // 16 for i in selected}
            pages.append(len(changed))
            result = []
            for i in range(0, size, 16):
                if not rows:
                    # At most two directory groups in one 16-item leaf.
                    left = min(16, 1000 - i % 1000)
                    n = width(i + 15)
                    length = 1 + left * row_size((width(i), 0, 0)) + (16 - left) * row_size((n, 0, 0))
                else:
                    group = rows[i:i + 16]
                    n = group[-1][0]
                    length = 1 + sum(map(row_size, group))
                if edited is not None and i // 16 not in changed:
                    result.append(edited[len(pages) - 1][i // 16])
                else:
                    result.append((n, cursor, length))
                    cursor += length
                    if i // 16 in changed:
                        read += length
            selected = changed
            rows = result
            size = len(rows)
            if edited is None:
                layers.append(rows)
        return cursor, read, pages

    layers = []
    before, read, counts = layer(8192, None)
    after, _, _ = layer(before, layers)
    portable = len('{"format":"MFD1-json-v1","revision":2,"files":[]}\n') - 1
    portable += sum(1000 * (72 + width(i * 1000)) for i in range(100))
    expected = dict(format="MFDI1", pagesRead=sum(counts), pagesWritten=sum(counts),
                    bytesRead=read, bytesWritten=after - before + 4096,
                    committedBytes=after, portableBytes=portable)
    return dict(index_before_bytes=before, selected_pages_by_level=counts, update_io=expected)


def index(raw, baseline):
    check(raw["entries"] == 100000 and raw["files_on_disk"] == 100000, "expected a complete directory")
    check(raw["system"] in PREVIOUS_BINARY, "unexpected operating system")
    check(raw["binaries"]["v0.44.9"] == PREVIOUS_BINARY[raw["system"]], "previous binary mismatch")
    layout = index_layout()
    check(raw["update_io"] == layout["update_io"], "wrong logical page or byte counts")
    check(raw["binaries"]["portable"] == raw["binaries"]["index"], "inconsistent current binary")
    if baseline is not None:
        for field in ("entries", "files_on_disk", "input_sha256", "output_sha256", "receipt", "update_io"):
            check(raw[field] == baseline[field], "baseline mismatch in " + field)
        if raw["system"] == baseline["system"]:
            check(raw["binaries"]["v0.44.9"] == baseline["binaries"]["v0.44.9"], "previous binary mismatch")
    for field, expected in inventory().items():
        check(raw[field] == expected, "wrong inventory " + field)
    labels = ("portable", "index", "v0.44.9", "selected", "export", "import", "full_once")
    fields = ("ms",) if raw["system"] == "Windows" else ("ms", "rss_mib")
    medians = {}
    check(set(raw["timings"]) == set(labels), "unexpected timing groups")
    for key in labels:
        count = 1 if key == "full_once" else raw["rounds"]
        values = summaries(raw["timings"][key], count, fields)
        medians[key] = {field: round(value, 3) for field, value in values.items()}
    check(raw["medians"] == medians, "incorrect stored median")
    return dict(workload="index", rounds=raw["rounds"], full_verifications=1,
                binary_sha256=digest(raw["binaries"]["index"]), previous_sha256=digest(raw["binaries"]["v0.44.9"]),
                independent=layout, input_sha256=digest(raw["input_sha256"]), output_sha256=digest(raw["output_sha256"]),
                receipt=digest(raw["receipt"]), medians=medians, inventory_matches_baseline=True if baseline is not None else None,
                scope="Recomputed logical page and byte counts, MFD1 inventory hashes and receipt.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("record", help="current JSON file, or - for stdin")
    parser.add_argument("--baseline", help="second JSON record for the same workload")
    args = parser.parse_args()
    try:
        current, fingerprint = load(args.record)
        prior, previous = load(args.baseline) if args.baseline else (None, None)
        audit = index if "update_io" in current else external
        result = audit(current, prior)
        result.update(record_sha256=fingerprint, baseline_record_sha256=previous, ok=True)
        print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
    except (OSError, TypeError, KeyError, ValueError, OverflowError) as error:
        parser.error(str(error) if type(error) is ValueError else "invalid or unreadable benchmark record")
