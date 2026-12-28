"""Regenerate the fictional SIM-RIVER timetable without fetching any transit data."""
import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def timetable(first_sequence):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["trip_id", "stop_sequence", "stop_id", "departure_time"])
    for index, station in enumerate("ABCDEF"):
        sequence = 10 * (index + 1)
        if sequence >= first_sequence:
            writer.writerow(["SIM-RIVER", sequence, f"SIM-{station}", f"15:{2 + 8 * index:02}:00"])
    return out.getvalue().encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="accepted for suite compatibility, always offline")
    parser.add_argument("--write", action="store_true", help="regenerate both CSVs")
    args = parser.parse_args()
    meta = json.loads((ROOT / "case.json").read_bytes())
    if meta["kind"] != "synthetic" or any(k in meta for k in ("before_url", "after_url", "before_sha256", "after_sha256")):
        raise ValueError("Synthetic inputs must not claim upstream archives")
    if sha256((ROOT / "record.txt").read_bytes()).hexdigest() != meta["record_sha256"]:
        raise ValueError("record.txt checksum mismatch")
    for side, first in (("before", 10), ("after", 40)):
        path = ROOT / f"{side}.csv"
        data = timetable(first)
        if args.write:
            path.write_bytes(data)
        elif path.read_bytes() != data:
            raise ValueError(f"{path.name} differs from the synthetic timetable")
    print("SIM-RIVER: synthetic timetable verified offline (no upstream data)")


if __name__ == "__main__":
    main()
