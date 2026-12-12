"""Check the archived F1DB files and reproduce the two top-ten tables."""
import argparse
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent


def project(data):
    # These fixed files are flat lists. Read only three bare scalar fields.
    entries = re.split(r"(?m)^- position: ", data.decode("utf-8"))[1:]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["driverId", "position", "points"])
    ids, ranks = set(), []
    for entry in entries:
        rank = entry.splitlines()[0]
        if not rank.isdigit() or not 1 <= int(rank) <= 10:
            continue
        driver, = re.findall(r"(?m)^  driverId: ([a-z0-9-]+)$", entry)
        points, = re.findall(r"(?m)^  points: ([0-9]+)$", entry)
        ids.add(driver)
        ranks.append(int(rank))
        writer.writerow([driver, rank, points])
    if len(ids) != 10 or ranks != list(range(1, 11)):
        raise ValueError("Expected the first ten positions with unique driver IDs")
    return out.getvalue().encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="also compare with pinned files")
    parser.add_argument("--write", action="store_true", help="regenerate the output CSVs")
    args = parser.parse_args()
    meta = json.loads((ROOT / "case.json").read_text(encoding="utf-8"))
    if hashlib.sha256((ROOT / "record.txt").read_bytes()).hexdigest() != meta["record_sha256"]:
        raise ValueError("record.txt checksum mismatch")
    outputs = {}
    for side in ("before", "after"):
        data = (ROOT / f"{side}.source.yml").read_bytes()
        if hashlib.sha256(data).hexdigest() != meta[f"{side}_sha256"]:
            raise ValueError(f"{side} source checksum mismatch")
        if args.online:
            with urlopen(meta[f"{side}_url"], timeout=60) as response:
                if response.read() != data:
                    raise ValueError(f"{side} upstream file mismatch")
        outputs[ROOT / f"{side}.csv"] = project(data)
    for path, result in outputs.items():
        if args.write:
            path.write_bytes(result)
        elif result != path.read_bytes():
            raise ValueError(f"{path.name} differs from projected data")
    print("F1DB: verified both result tables")


if __name__ == "__main__":
    main()
