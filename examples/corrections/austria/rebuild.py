"""Reproject all Austrian results through 1948 from the two complete archives."""
import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent


def project(raw):
    source = csv.reader(io.StringIO(raw.decode("utf-8")), strict=True)
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(next(source))
    writer.writerows(r for r in source if "Austria" in r[1:3] and r[0][:4] <= "1948")
    return output.getvalue().encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    meta = json.loads((HERE / "case.json").read_bytes())
    if hashlib.sha256((HERE / "record.txt").read_bytes()).hexdigest() != meta["record_sha256"]:
        raise ValueError("Record changed")
    for side in ("before", "after"):
        raw = gzip.decompress((HERE.parents[1] / "austria-correction" / f"{side}.csv.gz").read_bytes())
        if hashlib.sha256(raw).hexdigest() != meta[side + "_sha256"]:
            raise ValueError("Archive changed")
        if args.online:
            with urlopen(meta[side + "_url"], timeout=60) as response:
                if response.read() != raw:
                    raise ValueError("Upstream bytes changed")
        path = HERE / (side + ".csv")
        if args.write:
            path.write_bytes(project(raw))
        elif project(raw) != path.read_bytes():
            raise ValueError("Selection mismatch")
    print("Austria full archives verified")
