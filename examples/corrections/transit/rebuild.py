"""Check Trainline source excerpts and reproduce the two station tables."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent


def project(data):
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8")), delimiter=";", strict=True))
    if [row["id"] for row in rows] != ["15461", "29007", "74282"]:
        raise ValueError("Unexpected station IDs or order")
    out = io.StringIO()
    columns = ["id", "name", "parent_station_id", "sncf_tvs_id"]
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode("utf-8")


def fetch_excerpt(meta, side):
    with urlopen(meta[f"{side}_url"], timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != meta[f"{side}_sha256"]:
        raise ValueError(f"{side} full source checksum mismatch")
    lines = data.splitlines(keepends=True)
    return b"".join(lines[n - 1] for n in meta["source_lines"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="also verify full sources and excerpt bytes")
    parser.add_argument("--write", action="store_true", help="regenerate the output CSVs")
    args = parser.parse_args()
    meta = json.loads((ROOT / "case.json").read_text(encoding="utf-8"))
    if hashlib.sha256((ROOT / "record.txt").read_bytes()).hexdigest() != meta["record_sha256"]:
        raise ValueError("record.txt checksum mismatch")
    outputs = {}
    for side in ("before", "after"):
        data = (ROOT / f"{side}.source.csv").read_bytes()
        if hashlib.sha256(data).hexdigest() != meta[f"{side}_excerpt_sha256"]:
            raise ValueError(f"{side} excerpt checksum mismatch")
        if args.online and fetch_excerpt(meta, side) != data:
            raise ValueError(f"{side} source excerpt mismatch")
        outputs[ROOT / f"{side}.csv"] = project(data)
    for path, result in outputs.items():
        if args.write:
            path.write_bytes(result)
        elif result != path.read_bytes():
            raise ValueError(f"{path.name} differs from projected data")
    print("Trainline: verified both station tables")


if __name__ == "__main__":
    main()
