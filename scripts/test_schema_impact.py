"""Check row transitions through the public CLI against independent SQL and CSV readers."""
import csv
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/cli.mjs"


def call(before, after, data, *options, status):
    result = subprocess.run(["node", str(CLI), "schema", "impact", str(before),
                             str(after), str(data), *options], capture_output=True, encoding="utf8")
    assert result.returncode == status, (result.returncode, result.stdout, result.stderr)
    return json.loads(result.stdout or result.stderr)


def iana():
    directory = ROOT / "examples/iana-tzdb"
    before, after, data = (directory / s for s in ("schema.json", "single-country.schema.json", "zones.csv"))
    with data.open(encoding="utf8", newline="") as stream, sqlite3.connect(":memory:") as db:
        rows = csv.DictReader(stream)
        db.execute("create table zones (zone text primary key, countries text not null)")
        db.executemany("insert into zones values (?, ?)", ((r["zone"], r["country_codes"]) for r in rows))
        affected = [r[0] for r in db.execute("select rowid from zones where length(countries)>2 order by rowid")]
        total = db.execute("select count(*) from zones").fetchone()[0]
    assert (total, len(affected)) == (312, 34)
    for left, right, status in ((before, after, 1), (after, before, 0)):
        for limit in (0, 3, 100):
            result = call(left, right, data, "--max-examples", str(limit), status=status)
            summary = result["impact"]
            assert result["complete"] and result["ok"] == (status == 0)
            assert (summary["rows"], summary["accepted_by_both"], summary["invalid_in_both"]) == (312, 278, 0)
            assert (summary["newly_invalid"], summary["newly_valid"]) == ((34, 0) if status else (0, 34))
            samples = summary["regressions" if status else "recoveries"]
            assert [e["diagnostic"]["row"] for e in samples] == affected[:limit]
            assert all(e["diagnostic"]["field"] == "country_codes" and
                       e["diagnostic"]["code"] == "maxLength" for e in samples)
    print("IANA 2025b: SQLite and MoonFriction agree on all 34 changed rows, forward and reverse.")


def fixtures(work):
    before, after, data = (work / s for s in ("old.json", "new.json", "records.csv"))
    for file, values in [(before, ["old", "both"]), (after, ["both", "new"])]:
        file.write_text(json.dumps({"fields": [{"name": "status", "constraints": {"enum": values}},
                                                {"name": "memo"}]}))
    data.write_bytes('status|memo\r\nold|"a\r\nb"\r\nnew|中文\r\nother|c\r\nboth|d'.encode('utf-8-sig'))
    result = call(before, after, data, "--delimiter", "|", status=1)["impact"]
    assert [result[k] for k in ("accepted_by_both", "invalid_in_both", "newly_invalid", "newly_valid")] == [1]*4
    assert result["regressions"][0]["lines"] == [2, 3]
    assert result["recoveries"][0]["lines"] == [4, 4]
    # Exercise every byte boundary through the same API and incremental UTF-8 decoder.
    probe = """import {schemaImpact} from './scripts/cli.mjs';
      console.log(JSON.stringify(await schemaImpact(...process.argv.slice(1), ['--delimiter','|'], 1)));"""
    chunks = subprocess.check_output(["node", "--input-type=module", "-e", probe, str(before), str(after), str(data)],
                                     cwd=ROOT, encoding="utf8")
    assert json.loads(chunks)["impact"] == result
    data.write_bytes(data.read_bytes() + b'\r\nold|"unfinished')
    incomplete = call(before, after, data, "--delimiter", "|", status=2)
    assert not incomplete["complete"] and "impact" not in incomplete
    assert incomplete["errors"][0]["code"] == "csv"
    assert not call(before, after, data, "--max-examples", "-1", status=2)["complete"]
    assert not call(before, after, work / "missing.csv", status=2)["complete"]
    after.write_text('{"fields":[{"name":"renamed"}]}')
    assert call(before, after, data, status=2)["errors"][0]["code"] == "header"
    after.write_text("{")
    assert "new schema" in call(before, after, data, status=2)["errors"][0]["message"]
    print("Multiline, split UTF-8, recovery, mixed outcomes and incomplete inputs passed.")



def duplicate_lines(work):
    before, after, data = (work / name for name in ("plain.json", "unique.json", "dupes.csv"))
    fields = [{"name": "id", "type": "integer"}, {"name": "note"}]
    before.write_text(json.dumps({"fields": fields}))
    fields[0]["constraints"] = {"unique": True}
    after.write_text(json.dumps({"fields": fields}))
    data.write_bytes(b'id,note\r\n01,"a\r\nb"\r\n2,z\r\n1,x\r\n1,y\r\n2,w')
    first, expected = {}, []
    with data.open(newline="") as stream:
        reader = csv.reader(stream)
        next(reader)
        previous_end = reader.line_num
        for row in reader:
            start = previous_end + 1
            previous_end = reader.line_num
            span = [start, reader.line_num]
            key = int(row[0])
            if key in first:
                expected.append((span, first[key]))
            else:
                first[key] = span
    for left, right, group, status in [(before, after, "regressions", 1), (after, before, "recoveries", 0)]:
        examples = call(left, right, data, status=status)["impact"][group]
        assert [(e["lines"], e["first_occurrence_lines"]) for e in examples] == expected
    print("Duplicate locations match Python CSV physical lines in both schema directions.")


if __name__ == "__main__":
    iana()
    with tempfile.TemporaryDirectory() as tmp:
        fixtures(Path(tmp))
        duplicate_lines(Path(tmp))
