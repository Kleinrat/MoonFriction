"""Check disk-backed error reporting and key partitioning with independent CSV positions."""
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import subprocess
import tempfile


def run(exe, root):
    scratch = root / "sort"
    scratch.mkdir()
    manifest = root / "package.json"
    output = root / "错误明细.jsonl"
    cases = 0

    def audit(*flags, status=1, write=output, limit=3, external=True):
        nonlocal cases
        cmd = [exe, "validate", manifest, "--max-errors", str(limit), *flags]
        if external:
            cmd += ["--external", "--temp-dir", scratch]
        if write:
            cmd += ["--errors-jsonl", write]
        proc = subprocess.run(cmd, cwd=root, timeout=90, capture_output=True, env={**os.environ, "PATH": ""})
        assert proc.returncode == status, (cmd, proc.returncode, proc.stderr[:400], proc.stdout[:400])
        assert not list(scratch.iterdir()) and not list(root.glob(".mf-diagnostics-*"))
        cases += 1
        if status == 2:
            assert not proc.stdout and json.loads(proc.stderr)["complete"] is False
            return
        result = json.loads(proc.stdout)
        assert not proc.stderr and result["complete"] and result["ok"] == (status == 0)
        if write:
            with write.open(encoding="utf8") as data:
                lines = [json.loads(raw) for raw in data]
            assert len(lines) == result["error_count"]
            assert lines[:limit] == result["errors"]
            return result, lines
        return result

    def table(name, fields, **rules):
        return dict(name=name, path=name+".csv", schema=dict(fields=fields, **rules))

    def save(*tables):
        manifest.write_text(json.dumps(dict(resources=tables)), encoding="utf8")

    # Alter quotes, line boundaries and spelling of numeric equivalents.
    # A reference and a probe have different suffixes but must land together.
    keys = ["zone", "number"]
    cols = [dict(name="zone"), dict(name="number", type="integer"), dict(name="memo")]
    reference = dict(fields=keys, reference=dict(resource="master", fields=keys))
    master = table("master", cols, primaryKey=keys)
    items = table("items", cols, foreignKeys=[reference])
    save(master, items)
    zones = ["东站", "west", 'a\t"quoted"', "train🚂", "line\r\nbreak", "z,one"]
    with (root/"master.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(keys + ["memo"])
        for i in range(10500):
            writer.writerow([zones[i % len(zones)], str(i), 'a "note"'])
        writer.writerow([zones[2], "00002", "duplicate"])
    with (root/"items.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(keys + ["memo"])
        for i in range(24000):
            value = i % 10500
            writer.writerow([zones[value % len(zones)], str(value + (20000 if i % 2 else 0)).zfill(6),
                             "one\r\ntwo" if i % 7 == 0 else 'a "note"'])
    expected = Counter()
    known = {}
    for resource in ["master", "items"]:
        with (root/(resource+".csv")).open("r", encoding="utf8", newline="") as stream:
            rows = csv.reader(stream, strict=True)
            next(rows)
            line = rows.line_num + 1
            for row, (zone, number, _) in enumerate(rows, 1):
                key = zone, int(number)
                if resource == "master":
                    if key in known:
                        expected[("primary-key-duplicate", resource, row, line, rows.line_num, known[key])] += 1
                    else:
                        known[key] = line
                elif key not in known:
                    expected[("foreign-key", resource, row, line, rows.line_num, None)] += 1
                line = rows.line_num + 1
    assert sum(expected.values()) == 12001
    stats = []
    for count in (1, 4, 16):
        result, lines = audit("--partitions", str(count), "--memory-mib", str(count), limit=0 if count == 4 else 3)
        actual = Counter()
        for err in lines:
            src = err["source"]
            first = err.get("firstOccurrence", {}).get("startLine")
            assert src["path"] == err["resource"]+".csv"
            actual[(err["code"], err["resource"], err["row"], src["startLine"], src["endLine"], first)] += 1
        assert actual == expected
        assert result["stats"]["partitions"] == count and result["stats"]["journalBytes"] > 0
        stats.append(result["stats"])
        output.unlink()
    assert stats[0]["merges"] and stats[0]["runs"] > 1
    limited = audit("--memory-mib","1", write=None, limit=0)
    assert limited["error_count"] == 12001 and limited["stats"]["journalBytes"] == 0

    # Discover a type error in the last record *after* 1,000 missing PK
    # diagnostics. Neither those nor the dependent foreign keys survive it.
    (root/"master.csv").write_bytes(b'zone,number,memo\n' + b'a,,x\n'*1000 + b'a,bad,x\n')
    result, lines = audit("--partitions","2")
    assert len(lines) == 1 and (lines[0]["code"], lines[0]["row"]) == ("type",1001)
    previous = output.read_bytes()
    audit(status=2)
    assert output.read_bytes() == previous
    output.unlink()

    # Late unique failure suppresses provisional foreign keys from every
    # partition. Independent resources retain all of their samples.
    master["schema"]["fields"][1]["constraints"] = dict(unique=True)
    items["schema"]["fields"] = [dict(name="zone"), dict(name="number", type="integer"), dict(name="memo")]
    (root/"master.csv").write_bytes(b'zone,number,memo\na,1,a\na,01,b\n')
    save(master, items)
    result, lines = audit("--partitions","4")
    assert len(lines) == 1 and lines[0]["code"] == "unique"
    output.unlink()
    for parts in ("0", "3", "17", "8"):
        audit("--partitions",parts, "--memory-mib","4", status=2)
    audit(external=False, status=2)
    assert not output.exists()
    (root/"items.csv").write_bytes(b'zone,number,memo\nz,1,"not closed')
    audit(status=2)
    assert not output.exists()
    (root/"master.csv").write_bytes(b'zone,number,memo\na,1,a\n')
    (root/"items.csv").write_bytes(b'zone,number,memo\na,1,b\n')
    assert audit(status=0)[1] == [] and output.read_bytes() == b""
    output.unlink()
    # Oversize skipped columns still count towards the record bound.
    (root/"items.csv").write_bytes(b'zone,number,memo\na,1,"' + b'x'*280000 + b'"\n')
    audit("--memory-mib","1",status=2)
    assert not output.exists()
    assert audit("--memory-mib","2",status=0)[1] == []
    output.unlink()
    manifest.write_text('{"resources":[]}', encoding="utf8")
    assert audit(limit=0)[1][0]["code"]
    return dict(calls=cases, diagnostics_per_partitioning=sum(expected.values()), stats=stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    with tempfile.TemporaryDirectory(prefix="mf-journal-") as directory:
        print(json.dumps(run(parser.parse_args().binary.resolve(), Path(directory)), indent=2))
