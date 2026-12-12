"""Black-box checks for streamed reconcile exports, with no third-party dependencies.

python3 scripts/test_stream_exports.py [--cli PATH] [--baseline-cli PATH] [--stress]
Baseline bytes are compared for successful/complete exports only (exit 0 and 1).
Failures must never publish a staged report to stdout, irrespective of the baseline.
"""

import argparse
from collections import defaultdict
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CLI = ROOT / "scripts/cli.mjs"
KEYS = ["--key", "a", "x", "--key", "b", "y"]
HEADER = ["问题分类", "所在表", "起始行", "结束行", "原始编号（JSON数组）", "关联台账行号", "匹配方式"]
CATEGORY = {
    "missing_reference": "明细找不到编号",
    "ambiguous_reference": "明细对应多条台账记录",
    "empty_reference": "明细漏填编号",
    "duplicate_master": "台账重复登记",
    "empty_master": "台账漏填编号",
    "unused_master_keys": "尚无明细引用的台账编号",
}
MASTER_KINDS = {"duplicate_master", "empty_master", "unused_master_keys"}
WHITE_SPACE = ("\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680"
               "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
               "\u2009\u200a\u2028\u2029\u202f\u205f\u3000")
CHUNK = 65536


def row_bytes(row):
    stream = io.StringIO(newline="")
    csv.writer(stream).writerow(row)
    return stream.getvalue().encode("utf-8")


def write(path, rows):
    with path.open("wb") as stream:
        stream.write(b"\xef\xbb\xbf")
        for row in rows:
            stream.write(row_bytes(row))


def boundary_row(stream, row, pad_col, needle):
    # Place the first byte of the needle at the last byte of a 64 KiB block.
    row = list(row)
    row[pad_col] = "x"
    start = row_bytes(row).index(needle)
    row[pad_col] += "x" * ((CHUNK - 1 - stream.tell() - start) % CHUNK)
    encoded = row_bytes(row)
    assert (stream.tell() + encoded.index(needle)) % CHUNK == CHUNK - 1
    stream.write(encoded)


def records(path, keys):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader)
        positions = [header.index(key) for key in keys]
        last = reader.line_num
        for row in reader:
            start, last = last + 1, reader.line_num
            assert len(row) == len(header), row
            yield tuple(row[i] for i in positions), (start, last)


def oracle(master, detail, trim):
    def norm(raw):
        return tuple(x.strip(WHITE_SPACE) for x in raw) if trim else raw

    index = defaultdict(list)
    findings = []
    matched = detail_rows = 0
    for raw, span in records(master, ["a", "b"]):
        key = norm(raw)
        if "" in key:
            findings.append(("empty_master", raw, span, ()))
        else:
            if index[key]:
                findings.append(("duplicate_master", raw, span, (index[key][0][1],)))
            index[key].append((raw, span))
    used = set()
    for raw, span in records(detail, ["x", "y"]):
        detail_rows += 1
        key = norm(raw)
        if "" in key:
            findings.append(("empty_reference", raw, span, ()))
        elif key not in index:
            findings.append(("missing_reference", raw, span, ()))
        else:
            used.add(key)
            if len(index[key]) == 1:
                matched += 1
            else:
                findings.append(("ambiguous_reference", raw, span,
                                 tuple(row[1] for row in index[key][:2])))
    for key, entries in index.items():
        if key not in used:
            raw, span = entries[0]
            findings.append(("unused_master_keys", raw, span, ()))
    status = int(matched != detail_rows or any(f[0] in ("empty_master", "duplicate_master")
                                              for f in findings))
    return findings, status


def csv_findings(payload, trim):
    assert payload.startswith(b"\xef\xbb\xbf") and payload.endswith(b"\r\n")
    assert payload.count(b"\xef\xbb\xbf") == 1, "unexpected additional BOM"
    assert b"\n" not in payload.replace(b"\r\n", b""), "non-CRLF CSV row"
    reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    assert next(reader) == HEADER
    names = {title: name for name, title in CATEGORY.items()}
    found = []
    for row in reader:
        title, side, start, end, raw, links, policy = row
        kind = names[title]
        assert side == ("台账" if kind in MASTER_KINDS else "明细")
        assert policy == ("忽略首尾空白" if trim else "严格匹配")
        witnesses = []
        if links:
            assert links.startswith("第 ") and links.endswith(" 行")
            for text in links[2:-2].split("、"):
                start_end = [int(x) for x in text.split("–")]
                witnesses.append((start_end[0], start_end[-1]))
        found.append((kind, tuple(json.loads(raw)), (int(start), int(end)), tuple(witnesses)))
    return found


def uri(file, directory):
    # CLI uses a relative percent-encoded URI only when below the consumer's cwd.
    try:
        return quote(file.resolve().relative_to(directory.resolve()).as_posix(), safe="/!~*'()")
    except ValueError:
        return file.resolve().as_uri()


def location(item):
    physical = item["physicalLocation"]
    artifact = physical["artifactLocation"]
    assert artifact.get("uriBaseId") == (None if artifact["uri"].startswith("file:") else "%SRCROOT%")
    region = physical["region"]
    return artifact["uri"], (region["startLine"], region["endLine"])


def sarif_findings(payload, master, detail):
    assert payload.endswith(b"\n")
    log = json.loads(payload)
    assert log["version"] == "2.1.0"
    run, = log["runs"]
    rules = run["tool"]["driver"]["rules"]
    ids = [rule["id"] for rule in rules]
    assert set(ids) == {"reconcile." + kind for kind in CATEGORY}
    assert len(ids) == 6
    findings = []
    for item in run["results"]:
        rule = item["ruleId"]
        assert ids[item["ruleIndex"]] == rule
        kind = rule.split(".", 1)[1]
        assert item["level"] == ("note" if kind == "unused_master_keys" else "error")
        assert item["message"]["text"]
        primary, = item["locations"]
        filename, span = location(primary)
        assert filename == (master if kind in MASTER_KINDS else detail)
        links = []
        for i, witness in enumerate(item.get("relatedLocations", []), 1):
            filename, linked = location(witness)
            assert filename == master and witness["id"] == i
            assert witness["message"]["text"]
            links.append(linked)
        findings.append((kind, span, tuple(links)))
    return findings


def command(cli, m, d, fmt, options=(), heap=None):
    return ["node", *([] if heap is None else [f"--max-old-space-size={heap}"]),
            str(cli), "reconcile", str(m), str(d), *options, "--format", fmt]


def isolated_env(temp):
    return dict(os.environ, TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp))


def run(cli, directory, temp, m, d, fmt, options=(), heap=None, **kwargs):
    kwargs.setdefault("stdout", subprocess.PIPE)
    kwargs.setdefault("stderr", subprocess.PIPE)
    return subprocess.run(command(cli, m, d, fmt, options, heap),
                          cwd=directory, env=isolated_env(temp), timeout=180, **kwargs)


def assert_status(result, expected, label):
    assert result.returncode == expected, (label, result.returncode, result.stderr[-2000:])
    assert not result.stderr, (label, result.stderr[-2000:])


def assert_cleanup(temp):
    assert not list(temp.iterdir()), ("stale staged data", list(temp.iterdir()))


def valid_case(args, root, m, d, trim, limits):
    directory = root / "consumer"
    temp = root / "scratch"
    wanted, status = oracle(m, d, trim)
    for fmt in ("csv", "sarif"):
        previous = None
        for limit in limits:
            options = KEYS + (["--trim-keys"] if trim else []) + ["--max-examples", limit]
            result = run(args.cli, directory, temp, m, d, fmt, options)
            assert_status(result, status, (fmt, trim, limit))
            if fmt == "csv":
                actual, expected = csv_findings(result.stdout, trim), wanted
            else:
                actual = sarif_findings(result.stdout, uri(m, directory), uri(d, directory))
                expected = [(kind, span, related) for kind, _, span, related in wanted]
            assert actual == expected, (fmt, trim, len(actual), len(expected),
                                        next(((a, b) for a, b in zip(actual, expected) if a != b), None))
            if previous is not None:
                assert previous == result.stdout, (fmt, "--max-examples changed export")
            previous = result.stdout
            assert_cleanup(temp)
            if args.baseline_cli:
                reference = run(args.baseline_cli, directory, temp, m, d, fmt, options)
                assert_status(reference, status, ("baseline", fmt, trim, limit))
                assert result.stdout == reference.stdout, (fmt, trim, limit, "baseline byte mismatch",
                                                           len(result.stdout), len(reference.stdout))
                assert_cleanup(temp)


def fixtures(args, root):
    directory = root / "consumer"
    m = directory / "main #%" / "账🧪.csv"
    d = root / "outside % #" / "明细.csv"
    m.parent.mkdir()
    d.parent.mkdir()
    # Detail key order differs from the header. Include an outside-root URI, same
    # normalized but different raw unused keys, and first/second witness spans.
    with m.open("wb") as stream:
        stream.write(b"\xef\xbb\xbf")
        stream.write(row_bytes(["memo", "a", "b"]))
        boundary_row(stream, ["", "🌊 a", "001"], 0, "🌊".encode())
        boundary_row(stream, ["", "🌊 a", '001"'], 0, b'""')
        boundary_row(stream, ["", "line\r\nbreak", "b"], 0, b"\r\n")
        for row in [
            ["memo", "\u00a0🌊 a ", "001\u3000"],
            ["m\nmultiline", "🌊 a", "001"],
            ["blank", "", "01"], ["space", "\u00a0\u3000", "1"],
            ["unused", " unused ", "z"], ["unused twice", "unused", "z"],
            ["unused 2", "a,b", 'literal "quote"'],
            ["collision test", "a|b", "c"], ["collision test", "a", "b|c"],
            ["unused-case", "UPPER", "x"], ["matched", "lower", "x"],
        ]:
            stream.write(row_bytes(row))
    with d.open("wb") as stream:
        stream.write(b"\xef\xbb\xbf")
        stream.write(row_bytes(["y", "memo", "x"]))
        boundary_row(stream, ["001", "", "🌊 a"], 1, "🌊".encode())
        boundary_row(stream, ["b", "", "line\r\nbreak"], 1, b"\r\n")
        boundary_row(stream, ["x", "", 'missing"key'], 1, b'""')
        for row in [
            ['001"', "newline\nin memo", "🌊 a"],
            ["001", "", "\u00a0🌊 a "], ["1", "", "\u3000"], ["", "", "other"],
            ["x", "", "=1+1"], ["x", "", "one,more\nline"], ["x", "", "lower"],
            ["c", "", "a|b"], ["b|c", "", "a"],
        ]:
            stream.write(row_bytes(row))
    for trim in (False, True):
        valid_case(args, root, m, d, trim, ["0", "1", "1000"])
    for master_rows, detail_rows in [
        ([], []), ([["M", "01"]], [["M", "01"]]),
        ([["M", "01"], ["U", "02"]], [["M", "01"]]),
        ([["U", "01"], ["U", "01"]], []),
    ]:
        write(m, [["a", "b"], *master_rows])
        write(d, [["x", "y"], *detail_rows])
        valid_case(args, root, m, d, False, ["0"])
    print("Complete exports: both statuses, ordered six-category tuple findings, physical spans, "
          "chunk boundaries, URIs and sample-limit independence." + (" Baseline bytes identical." if args.baseline_cli else ""))


def require_failure(result, temp, label):
    assert result.returncode == 2, (label, result.returncode, result.stderr[-1500:])
    assert result.stdout == b"", (label, "published incomplete stdout", result.stdout[:300])
    assert result.stderr.strip(), (label, "no diagnostic")
    assert_cleanup(temp)


def failures(args, root):
    directory, temp = root / "consumer", root / "scratch"
    m, d = directory / "master.csv", directory / "detail.csv"
    # Enough valid/missing rows to flush many staged chunks before discovering
    # late errors. Exercise both master and detail failure, including decoder EOF.
    master_prefix = b"a,b\r\n" + b"dup,01\r\n" * 20000
    detail_prefix = b"x,y\r\n" + b"missing,01\r\n" * 20000
    for name, suffix in [
        ("unterminated quote", b'"open,01'),
        ("late short row", b"short\r\n"),
        ("bad UTF-8", b"bad,\xff\r\n"),
        ("truncated UTF-8", b"bad,\xf0\x9f"),
    ]:
        for master in (False, True):
            m.write_bytes(master_prefix + (suffix if master else b""))
            d.write_bytes(detail_prefix + (b"" if master else suffix))
            for fmt in ("csv", "sarif"):
                require_failure(run(args.cli, directory, temp, m, d, fmt, KEYS), temp,
                                (fmt, "master" if master else "detail", name))
    write(m, [["a", "b"], ["A", "B"]])
    write(d, [["x", "y"], ["A", "B"]])
    for fmt in ("csv", "sarif"):
        for options in (["--key", "a", "absent"], ["--key", "a", "x", "--key", "a", "y"]):
            require_failure(run(args.cli, directory, temp, m, d, fmt, options), temp, (fmt, options))
        require_failure(run(args.cli, directory, temp, m, directory / "absent.csv", fmt, KEYS),
                        temp, (fmt, "absent file"))
    print("Late invalid CSV/UTF-8, invalid keys and absent inputs: status 2, no stdout, no staged leftovers.")



def sarif_items(stream):
    # Bounded Python-side JSON iteration over the CLI's compact result array.
    marker = '"results":['
    buffer = stream.read(CHUNK)
    offset = buffer.index(marker) + len(marker)
    metadata = json.loads(buffer[:offset] + "]}]}")
    assert metadata["version"] == "2.1.0"
    assert len(metadata["runs"]) == 1
    decoder = json.JSONDecoder()
    first = True
    while True:
        if offset == len(buffer):
            buffer = stream.read(CHUNK)
            offset = 0
        assert buffer
        if buffer[offset] == "]":
            assert (buffer[offset:] + stream.read()).strip() == "]}]}"
            return
        if not first:
            assert buffer[offset] == ","
            offset += 1
        first = False
        while True:
            try:
                item, offset = decoder.raw_decode(buffer, offset)
                break
            except json.JSONDecodeError:
                chunk = stream.read(CHUNK)
                assert chunk, "truncated SARIF result"
                buffer = buffer[offset:] + chunk
                offset = 0
        yield item


def stress(args, root):
    directory, temp = root / "consumer", root / "scratch"
    m, d = directory / "stress-master.csv", directory / "stress-detail.csv"
    # A single CSV cell larger than the staging buffer with UTF-8 astral characters.
    # Verify both the direct write and the buffered rows surrounding it.
    original = csv.field_size_limit(2 ** 21)
    try:
        write(m, [["a", "b"], ["valid", "1"]])
        write(d, [["x", "y"], ["before", "2"], ['大🌊"\r\n' * 41000, "3"], ["after", "4"]])
        valid_case(args, root, m, d, False, ["0"])
    finally:
        csv.field_size_limit(original)
    count, heap = 120_000, 48
    missing = 'unknown-\u6c34-\U0001f30a-"not a match"'
    write(m, [["a", "b", "note"], ["ok", "01", ""]])
    with d.open("wb") as f:
        f.write(row_bytes(["x", "y", "note"]))
        f.write(row_bytes(["ok", "01", ""]))
        # Non-key bytes should not have to remain in the Node heap. The total
        # file size stays below the CLI's 16 MiB input policy.
        for i in range(count):
            f.write(row_bytes([missing, str(i), "filler-\u6c34-" + "x" * 50]))
        f.write(row_bytes(["ok", "01", ""]))
    assert CHUNK < d.stat().st_size < 16 * 1024 * 1024, d.stat().st_size
    for fmt in ("csv", "sarif"):
        out = root / ("stress." + fmt)
        with out.open("wb") as stdout:
            result = run(args.cli, directory, temp, m, d, fmt, KEYS + ["--max-examples", "0"],
                         heap=heap, stdout=stdout)
        assert_status(result, 1, ("bounded heap", fmt, count, heap))
        assert_cleanup(temp)
        if fmt == "csv":
            with out.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, strict=True)
                assert next(reader) == HEADER
                seen = 0
                for seen, row in enumerate(reader, 1):
                    assert row[:4] == [CATEGORY["missing_reference"], "明细", str(seen+2), str(seen+2)]
                    assert json.loads(row[4]) == [missing, str(seen-1)]
                    assert row[5:] == ["", "严格匹配"]
        else:
            with out.open(encoding="utf-8") as stream:
                seen = 0
                for seen, item in enumerate(sarif_items(stream), 1):
                    assert item["ruleId"] == "reconcile.missing_reference" and item["level"] == "error"
                    primary, = item["locations"]
                    assert location(primary) == (d.name, (seen+2, seen+2))
                    assert "relatedLocations" not in item
        assert seen == count, (fmt, seen, count)
        print(f"{fmt}: {count:,} findings ({out.stat().st_size:,} bytes), 48 MiB Node old-space limit.")
        out.unlink()

    # Downstream pipe closes after actually receiving export bytes; the CLI
    # cannot retract bytes already written but must not signal a usable report.
    for fmt in ("csv", "sarif"):
        process = subprocess.Popen(command(args.cli, m, d, fmt, KEYS, heap),
                                   cwd=directory, env=isolated_env(temp),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            first = process.stdout.read(4096)
            assert len(first) == 4096, (fmt, "no staged output to interrupt")
            process.stdout.close()
            process.stdout = None
            _, diagnostic = process.communicate(timeout=90)
            code = process.returncode
            assert code == 2, (fmt, "consumer stopped reading", code, diagnostic[-1500:])
            assert diagnostic.strip()
            assert_cleanup(temp)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

    # A non-directory private temp root catches temp initialization errors.
    blocked = root / "temp-is-a-file"
    blocked.write_bytes(b"do not overwrite")
    for fmt in ("csv", "sarif"):
        result = run(args.cli, directory, blocked, m, d, fmt, KEYS, heap)
        require_failure(result, temp, (fmt, "unusable temporary directory"))
        assert blocked.read_bytes() == b"do not overwrite"
    blocked.unlink()

    # POSIX file-size limit simulates a failed staged write after chunks have
    # already reached disk. SIG_IGN is inherited by exec so Node can report EFBIG.
    if os.name == "posix":
        import resource
        import signal

        def limit_file_size():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (2 * CHUNK, 2 * CHUNK))

        for fmt in ("csv", "sarif"):
            result = run(args.cli, directory, temp, m, d, fmt, KEYS, heap,
                         preexec_fn=limit_file_size, restore_signals=False)
            require_failure(result, temp, (fmt, "interrupted staged disk write"))
    else:
        print("POSIX staged file-size limit unavailable on this platform; skipped this injection.")
    print("Output interruption: actual nonzero exit, stderr diagnostic, temporary reports removed.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=DEFAULT_CLI)
    parser.add_argument("--baseline-cli", type=Path, help="Older compiled CLI to compare complete bytes/status")
    parser.add_argument("--stress", action="store_true", help="Run large-output and interruption tests")
    args = parser.parse_args()
    args.cli = args.cli.resolve()
    if args.baseline_cli:
        args.baseline_cli = args.baseline_cli.resolve()
    with tempfile.TemporaryDirectory(prefix="moonfriction-stream-exports-") as path:
        root = Path(path).resolve()
        (root / "consumer").mkdir()
        (root / "scratch").mkdir()
        fixtures(args, root)
        failures(args, root)
        if args.stress:
            stress(args, root)


if __name__ == "__main__":
    main()
