"""Check ONS source excerpts and reproduce the two UK trade tables."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent


def project(data):
    header, *rows = csv.reader(io.StringIO(data.decode("ascii")), strict=True)
    periods = ["2026 " + month for month in ("JAN", "FEB", "MAR", "APR", "MAY")]
    if header[0] != "CDID" or [row[0] for row in rows] != periods:
        raise ValueError("Unexpected CDID header or periods")
    indices = [header.index(code) for code in ("BOQM", "BPBN")]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["period", "BOQM", "BPBN"])
    for row in rows:
        writer.writerow([row[0], row[indices[0]], row[indices[1]]])
    return out.getvalue().encode("ascii")


def fetch_excerpt(meta, side):
    request = Request(meta[f"{side}_url"], headers={
        "User-Agent": "MoonFriction/0.37.0 (+https://github.com/Kleinrat/MoonFriction) Python-urllib"
    })
    with urlopen(request, timeout=90) as response:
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
    print("ONS: verified both UK trade tables")


if __name__ == "__main__":
    main()
