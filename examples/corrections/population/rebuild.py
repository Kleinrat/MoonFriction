"""Preserve the original ONS lines. Project only the corrected year, keeping text keys."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
MEMBER = "MYEB1_detailed_population_estimates_series_UK_(0114).csv"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def extract(data):
    with ZipFile(io.BytesIO(data)) as z:
        raw = z.read(MEMBER)
    lines = raw.splitlines(keepends=True)
    selected = [line for line in lines if line.startswith(b"S12000006,")]
    if len(selected) != 182 or selected != lines[61517:61699]:
        raise ValueError("Unexpected region or line range")
    return lines[0] + b"".join(selected)


def project(raw):
    dest = io.StringIO()
    writer = csv.writer(dest, lineterminator="\n")
    keys = ["lad2014_code", "sex", "Age"]
    writer.writerow(keys + ["population_2013"])
    for r in csv.DictReader(io.StringIO(raw.decode("ascii")), strict=True):
        value = int(r["population_2013"].replace(",", ""))
        writer.writerow([r[k] for k in keys] + [value])
    return dest.getvalue().encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    meta = json.loads((HERE / "case.json").read_bytes())
    if digest((HERE / "record.txt").read_bytes()) != meta["record_sha256"]:
        raise ValueError("Correction record changed")
    for side in ("before", "after"):
        raw = (HERE / f"{side}.source.csv").read_bytes()
        if digest(raw) != meta[side + "_excerpt_sha256"]:
            raise ValueError("Original lines changed")
        if args.online:
            request = Request(meta[side + "_url"], headers={
                "User-Agent": "MoonFriction/0.37.0 (+https://github.com/Kleinrat/MoonFriction) Python-urllib"
            })
            with urlopen(request, timeout=120) as response:
                data = response.read()
            if digest(data) != meta[side + "_sha256"] or extract(data) != raw:
                raise ValueError("Source or selection changed")
        path = HERE / f"{side}.csv"
        if args.write:
            path.write_bytes(project(raw))
        elif path.read_bytes() != project(raw):
            raise ValueError("Projection mismatch")
    print("ONS MYEB1 extracts verified")


if __name__ == "__main__":
    main()
