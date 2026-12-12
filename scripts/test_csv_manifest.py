"""Independent producer/receipt oracle for the delivery manifest CLI."""
import csv
import hashlib
import json
import pathlib
import shutil
import subprocess
import tempfile
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/csv-manifest"
CLI = ROOT / "scripts/cli.mjs"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def digest_json(value):
    return digest(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def run(*args, expected=0):
    result = subprocess.run(["node", str(CLI), "csv", "manifest", *map(str, args)],
                            cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == expected, (args, result.returncode, result.stdout, result.stderr)
    return json.loads(result.stdout if expected != 2 else result.stderr)


def read_records(path):
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        result = []
        previous_end = reader.line_num
        for row in reader:
            result.append((dict(zip(header, row)), [previous_end+1, reader.line_num]))
            previous_end = reader.line_num
        return header, result


def write_rows(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows([[row[k] for k in header] for row, _ in rows])


def check_oracle(payload, source):
    header, rows = read_records(source)
    snapshot = payload["snapshot"]
    assert payload["file_sha256"] == digest(source.read_bytes())
    assert payload["file_bytes"] == len(source.read_bytes())
    assert snapshot["row_count"] == len(rows)
    assert snapshot["header"] == header
    groups = Counter(tuple(row[c] for c in snapshot["groups"]) for row, _ in rows)
    assert {tuple(p["group"]): p["count"] for p in snapshot["partitions"]} == groups
    values = sorted(set(header)-set(snapshot["keys"])-set(snapshot["groups"]))
    assert snapshot["value_columns"] == values
    for record, (row, lines) in zip(snapshot["records"], rows):
        assert record["key"] == [row[c] for c in snapshot["keys"]]
        assert record["group"] == [row[c] for c in snapshot["groups"]]
        assert record["lines"] == lines
        assert record["value_sha256"] == digest_json([row[c] for c in values])


def test():
    with tempfile.TemporaryDirectory() as d:
        work = pathlib.Path(d)
        src = work / "source.csv"
        shutil.copy(EXAMPLE / "producer.csv", src)
        manifest = work / "manifest.json"
        bad = EXAMPLE / "received.csv"
        options = ("--batch-id", "独立批次", "--key", "tenant", "--key=order",
                   "--group", "date", "--group", "store")
        created = run("create", src, manifest, *options)
        original = manifest.read_bytes()
        envelope = json.loads(original)
        pin = envelope["manifest_sha256"]
        assert pin == digest_json(envelope["payload"]) == created["manifest_sha256"]
        assert envelope["payload"]["batch_id"] == "独立批次"
        check_oracle(envelope["payload"], src)
        # Checked-in replay artifact must also hash to the independently read fixture.
        fixture = json.loads((EXAMPLE / "manifest.json").read_text())
        check_oracle(fixture["payload"], EXAMPLE / "producer.csv")
        assert fixture["manifest_sha256"] == digest_json(fixture["payload"])
        clean = run("verify", manifest, src, "--manifest-sha256", pin)
        assert clean["file_match"] and clean["integrity_pin_checked"]
        # Producer CSV is no longer accessible to the verifier.
        header, rows = read_records(src)
        src.unlink()
        bad_report = run("verify", manifest, bad, expected=1)
        report = bad_report["report"]
        assert not bad_report["file_match"] and bad_report["complete"]
        _, received = read_records(bad)
        key_columns = ("tenant", "order")
        key = lambda row: tuple(row[c] for c in key_columns)
        expected_keys = Counter(key(row) for row, _ in rows)
        received_keys = Counter(key(row) for row, _ in received)
        assert {tuple(r["key"]) for r in report["missing"]} == expected_keys.keys()-received_keys.keys()
        assert {tuple(r["key"]) for r in report["added"]} == received_keys.keys()-expected_keys.keys()
        assert [(r["key"], r["expected"]["group"][-1], r["received"]["group"][-1]) for r in report["moved"]] == [
            (["A","004"], "west", "east")]
        assert [r["key"] for r in report["value_changed"]] == [["A","005"]]
        assert [(r["key"], [a["lines"] for a in r["received"]]) for r in report["ambiguous"]] == [
            (["A","006"], [[6,6],[7,7]])]
        gaps = report["missing_ranges"]
        assert [(g["kind"], g["expected_lines"], g["expected_rows"]) for g in gaps] == [
            ("internal_gap",[3,4],2), ("end_gap",[10,11],2)]
        assert gaps[1]["previous_received_lines"] == [[8,9]]
        assert not report["prefix_truncation_candidate"]
        balances = {b["group"][-1]:b for b in report["group_balances"]}
        assert balances["south"]["disappeared"] and balances["south"]["missing_count"] == 1
        assert balances["west"]["disappeared"] and balances["west"]["moved_out"] == 1
        for b in balances.values():
            assert b["received_count"] - b["expected_count"] == (
                b["added_count"] - b["missing_count"] + b["moved_in"] - b["moved_out"] +
                b["ambiguous_received"] - b["ambiguous_expected"])
        assert report["rekey_suspicions"][0]["expected"][0]["key"] == ["A","002"]
        assert report["rekey_suspicions"][0]["received"][0]["key"] == ["A","202"]
        # Identical counts can hide missing stable key.
        offset = work / "offset.csv"
        changed = [(dict(row),lines) for row, lines in rows]
        changed[1][0]["order"] = "202"
        write_rows(offset, header, changed)
        result = run("verify", manifest, offset, expected=1)["report"]
        assert result["expected_rows"] == result["received_rows"]
        assert [b["group"][-1] for b in result["group_balances"] if b["count_offset"]] == ["north"]
        assert len(result["missing"]) == len(result["rekey_suspicions"]) == 1
        # Truncation candidate only when retained semantic rows are a strict prefix.
        prefix = work / "prefix.csv"
        write_rows(prefix, header, rows[:-2])
        result = run("verify", manifest, prefix, expected=1)["report"]
        assert result["prefix_truncation_candidate"]
        assert result["missing_ranges"][0]["kind"] == "end_gap"
        series, = result["missing_sequences"]
        assert series["first_key"] == ["B", "002"] and series["last_key"] == ["B", "003"]
        assert series["count"] == 2 and series["group"] == ["2026-12-01","north"]
        # All records present but bytes reordered; never report exact delivery.
        reordered = work / "reordered.csv"
        write_rows(reordered, header, rows[::-1])
        result = run("verify", manifest, reordered, expected=1)
        assert not result["file_match"] and not result["report"]["missing"]
        # Duplicate source is refused rather than creating an uncertain expectation.
        duplicate = work / "duplicate.csv"
        write_rows(duplicate, header, rows+[rows[0]])
        run("create", duplicate, work/"duplicate.json", *options, expected=2)
        assert not (work/"duplicate.json").exists()
        # Existing manifest must not be overwritten.
        write_rows(src, header, rows)
        run("create", src, manifest, *options, expected=2)
        assert manifest.read_bytes() == original
        # Accidental edit, an invalid self-rehashed count, and wrong trusted pin.
        tampered = work / "tampered.json"
        envelope["payload"]["snapshot"]["row_count"] += 1
        tampered.write_text(json.dumps(envelope))
        run("verify", tampered, bad, expected=2)
        envelope["manifest_sha256"] = digest_json(envelope["payload"])
        tampered.write_text(json.dumps(envelope))
        run("verify", tampered, bad, expected=2)
        run("verify", manifest, bad, "--manifest-sha256","0"*64, expected=2)
        # Different value columns suppress hash comparison without hiding mismatch.
        fewer = work / "fewer.csv"
        write_rows(fewer, header[:-1], rows)
        result = run("verify", manifest, fewer, expected=1)["report"]
        assert not result["value_comparison_available"]
        assert not result["value_changed"]
        # Malformed mid-record truncation is an incomplete verification, not clean.
        broken = work / "broken.csv"
        broken.write_text("tenant,order,date,store,note,amount\nA,001,2026-12-01,north,\"partial")
        run("verify", manifest, broken, expected=2)
        # Multiple new/missing candidates with identical fingerprints remain ambiguous.
        many = work / "many.csv"
        many_manifest = work / "many.json"
        many_rows = [({"tenant":"T", "order":x, "date":"d","store":"s","note":"same","amount":"1"},[])
                     for x in ("01","02")]
        write_rows(many, header, many_rows)
        run("create", many, many_manifest, *options)
        for i, (row, _) in enumerate(many_rows):
            row["order"] = str(i+10)
        write_rows(many, header, many_rows)
        result = run("verify", many_manifest, many, expected=1)["report"]
        assert len(result["rekey_suspicions"]) == 1
        assert result["rekey_suspicions"][0]["ambiguous"]
        # Only one UTF-8 BOM belongs to the CSV framing; a second remains
        # literal data in the first column name and must not be dropped by Node.
        bom = work / "bom.csv"
        bom_manifest = work / "bom.json"
        bom.write_bytes(b"\xef\xbb\xbf\xef\xbb\xbfid,group,note\n1,A,ok\n")
        run("create", bom, bom_manifest, "--batch-id","bom","--key","\ufeffid","--group","group")
        assert json.loads(bom_manifest.read_text())["payload"]["snapshot"]["header"][0] == "\ufeffid"
        run("verify", bom_manifest, bom)
        # The in-memory mode rejects an oversized CSV, JSON, and row count.
        large = work / "large.csv"
        with large.open("wb") as f:
            f.truncate(16*1024*1024+1)
        run("create", large, work/"large.json", *options, expected=2)
        run("verify", manifest, large, expected=2)
        giant_manifest = work/"oversized.json"
        with giant_manifest.open("wb") as f:
            f.truncate(64*1024*1024+1)
        run("verify", giant_manifest, bad, expected=2)
        many_rows = work/"too-many-rows.csv"
        many_rows.write_text("id,g\n" + "".join(f"{i},g\n" for i in range(100001)))
        run("create", many_rows, work/"too-many.json", "--batch-id","big","--key","id","--group","g", expected=2)
    print(json.dumps({"oracle":"Python hashlib + csv","passed":True,
                      "fixture_missing":len(report["missing"]),
                      "fixture_moved":len(report["moved"]),
                      "fixture_rekey_candidates":len(report["rekey_suspicions"])}))


if __name__ == "__main__":
    test()
