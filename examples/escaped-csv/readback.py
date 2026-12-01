"""Check three original station records and their exported fields with Python's CSV reader."""
import csv
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = HERE / "readings.csv"


def read(path, **options):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.reader(stream, strict=True, **options))


def main():
    expected = read(SOURCE, delimiter="|", doublequote=False, escapechar="\\")
    assert expected[0] == ["id", "station", "note"] and len(expected) == 4
    assert expected[2] == ["S02", "北站", '阀门 A|B\n复核 "通过"']
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "readings.csv"
        proc = subprocess.run(["node", str(ROOT / "scripts/cli.mjs"), "csv", "normalize",
                               str(SOURCE), str(output), "--dialect", str(HERE / "dialect.json")],
                              check=True, capture_output=True, encoding="utf-8")
        summary = json.loads(proc.stdout)
        assert (summary["records"], summary["rows"], summary["columns"]) == (4, 3, 3)
        assert read(output) == expected
    print(json.dumps({"data_rows": 3, "fields_compared_including_header": 12,
                      "reading_at_north_station": dict(zip(expected[0], expected[2]))},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
